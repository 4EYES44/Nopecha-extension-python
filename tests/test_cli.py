from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from requests.exceptions import ConnectionError as RequestsConnectionError

from nopecha_extension import cli


MARKER = "automation-build-marker.txt"

AUTOMATION_MANIFEST = {
    "nopecha": {
        "key": "",
        "keys": [],
        "enabled": True,
        "disabled_hosts": [],
        "hcaptcha_auto_solve": True,
        "hcaptcha_auto_open": False,
        "recaptcha_auto_solve": False,
        "recaptcha_auto_open": False,
        "turnstile_auto_solve": True,
    },
    "name": "NopeCHA: CAPTCHA Solver",
    "version": "0.6.1",
    "version_name": "v0.6.1",
    "manifest_version": 3,
    "key": "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKC-extension-public-key",
}


def _automation_zip(manifest: dict | None = None) -> bytes:
    payload = AUTOMATION_MANIFEST if manifest is None else manifest
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("manifest.json", json.dumps(payload))
        archive.writestr(MARKER, "from-github-automation-zip")
        archive.writestr("popup.js", "apiKey: ''\n")
    return buf.getvalue()


def _zip_with_path(name: str) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("manifest.json", json.dumps(AUTOMATION_MANIFEST))
        archive.writestr(name, "escaped")
    return buf.getvalue()


def _make_extension(root: Path, manifest: dict | None = None) -> Path:
    manifest_path = root / "manifest.json"
    payload = AUTOMATION_MANIFEST if manifest is None else manifest
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    (root / "popup.js").write_text("apiKey: ''\n", encoding="utf-8")
    return manifest_path


class CliDownloadTest(unittest.TestCase):
    def _run_main(self, argv: list[str], fetch) -> tuple[int, str, str]:
        stdout = StringIO()
        stderr = StringIO()
        with patch("nopecha_extension.patcher._fetch_bytes", fetch), redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_download_defaults_to_latest_into_extensions_directory(self):
        fetched: list[str] = []

        def fake_fetch(url: str) -> bytes:
            fetched.append(url)
            return _automation_zip()

        with tempfile.TemporaryDirectory() as tmp:
            previous = os.getcwd()
            os.chdir(tmp)
            try:
                code, stdout, stderr = self._run_main(["download"], fake_fetch)
            finally:
                os.chdir(previous)
            destination = Path(tmp) / "extensions" / "NopeCHA"
            manifest_exists = (destination / "manifest.json").is_file()
            marker_exists = (destination / MARKER).is_file()

        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertEqual(
            fetched,
            [
                "https://github.com/NopeCHALLC/nopecha-extension/releases/latest/download/"
                "chromium_automation.zip"
            ],
        )
        self.assertTrue(manifest_exists)
        self.assertTrue(marker_exists)
        report = json.loads(stdout)
        self.assertEqual(report["version"], "latest")

    def test_download_out_and_pinned_version_without_api_key(self):
        fetched: list[str] = []
        zip_bytes = _automation_zip()

        def fake_fetch(url: str) -> bytes:
            fetched.append(url)
            return zip_bytes

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "unpacked"
            env_without_key = {k: v for k, v in os.environ.items() if k != "NOPECHA_API_KEY"}
            with patch.dict(os.environ, env_without_key, clear=True):
                code, stdout, stderr = self._run_main(
                    ["download", "--out", str(destination), "--version", "v0.6.1"],
                    fake_fetch,
                )
            manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
            marker = (destination / MARKER).read_text(encoding="utf-8")

        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertEqual(
            fetched,
            [
                "https://github.com/NopeCHALLC/nopecha-extension/releases/download/"
                "0.6.1/chromium_automation.zip"
            ],
        )
        self.assertEqual(marker, "from-github-automation-zip")
        self.assertEqual(manifest["name"], AUTOMATION_MANIFEST["name"])
        report = json.loads(stdout)
        self.assertEqual(report["downloaded"], str(destination.absolute()))
        self.assertEqual(report["version"], "0.6.1")

    def test_download_replaces_existing_unpacked_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "unpacked"
            destination.mkdir()
            (destination / "manifest.json").write_text("{}", encoding="utf-8")
            (destination / "stale.txt").write_text("old", encoding="utf-8")

            code, stdout, stderr = self._run_main(
                ["download", "--out", str(destination)],
                lambda url: _automation_zip(),
            )
            stale_exists = (destination / "stale.txt").exists()
            manifest_exists = (destination / "manifest.json").is_file()

        self.assertEqual(code, 0, stderr)
        self.assertFalse(stale_exists)
        self.assertTrue(manifest_exists)
        self.assertEqual(json.loads(stdout)["version"], "latest")

    def test_download_invalid_zip_fails_with_exit_one_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "unpacked"
            code, stdout, stderr = self._run_main(
                ["download", "--out", str(destination)],
                lambda url: b"not a zip",
            )
            exists = destination.exists()

        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("not a valid zip", stderr)
        self.assertNotIn("Traceback", stderr)
        self.assertFalse(exists)

    def test_download_corrupt_or_unsafe_zip_leaves_existing_destination_intact(self):
        cases = {
            "corrupt": (b"not a zip", "not a valid zip"),
            "zip-slip": (_zip_with_path("../escaped.txt"), "unsafe path"),
        }
        for name, (payload, message) in cases.items():
            with self.subTest(name):
                with tempfile.TemporaryDirectory() as tmp:
                    destination = Path(tmp) / "unpacked"
                    destination.mkdir()
                    _make_extension(destination)
                    marker = destination / "keep.txt"
                    marker.write_text("keep", encoding="utf-8")
                    parent_entries_before = set(os.listdir(tmp))
                    code, stdout, stderr = self._run_main(
                        ["download", "--out", str(destination)],
                        lambda url, payload=payload: payload,
                    )
                    parent_entries_after = set(os.listdir(tmp))
                    marker_text = marker.read_text(encoding="utf-8")
                    manifest = json.loads(
                        (destination / "manifest.json").read_text(encoding="utf-8")
                    )
                    escaped_exists = (Path(tmp) / "escaped.txt").exists()

                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                self.assertIn(message, stderr)
                self.assertNotIn("Traceback", stderr)
                self.assertEqual(marker_text, "keep")
                self.assertEqual(manifest, AUTOMATION_MANIFEST)
                self.assertFalse(escaped_exists)
                self.assertEqual(parent_entries_before, parent_entries_after)

    def test_download_network_error_exits_one(self):
        def failing_fetch(url: str) -> bytes:
            raise RequestsConnectionError("network down")

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "unpacked"
            code, stdout, stderr = self._run_main(
                ["download", "--out", str(destination)], failing_fetch
            )
            exists = destination.exists()

        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("network down", stderr)
        self.assertNotIn("Traceback", stderr)
        self.assertFalse(exists)

    def test_download_rejects_regular_file_destination(self):
        fetched: list[str] = []

        def fake_fetch(url: str) -> bytes:
            fetched.append(url)
            return _automation_zip()

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "existing-file"
            destination.write_text("keep", encoding="utf-8")
            code, stdout, stderr = self._run_main(
                ["download", "--out", str(destination)], fake_fetch
            )
            content = destination.read_text(encoding="utf-8")

        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertTrue(stderr.strip())
        self.assertNotIn("Traceback", stderr)
        self.assertEqual(fetched, [])
        self.assertEqual(content, "keep")

    def test_download_refuses_non_empty_directory_without_force(self):
        fetched: list[str] = []

        def fake_fetch(url: str) -> bytes:
            fetched.append(url)
            return _automation_zip()

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "unpacked"
            destination.mkdir()
            (destination / "stale.txt").write_text("old", encoding="utf-8")
            code, stdout, stderr = self._run_main(
                ["download", "--out", str(destination)], fake_fetch
            )
            stale = (destination / "stale.txt").read_text(encoding="utf-8")
            manifest_exists = (destination / "manifest.json").exists()

        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("--force", stderr)
        self.assertNotIn("Traceback", stderr)
        self.assertEqual(fetched, [])
        self.assertEqual(stale, "old")
        self.assertFalse(manifest_exists)

    def test_download_force_replaces_non_empty_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "unpacked"
            destination.mkdir()
            (destination / "stale.txt").write_text("old", encoding="utf-8")
            code, stdout, stderr = self._run_main(
                ["download", "--out", str(destination), "--force"],
                lambda url: _automation_zip(),
            )
            stale_exists = (destination / "stale.txt").exists()
            manifest_exists = (destination / "manifest.json").is_file()

        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertTrue(manifest_exists)
        self.assertFalse(stale_exists)
        self.assertEqual(json.loads(stdout)["version"], "latest")

    def test_download_rejects_guarded_out_paths(self):
        fetched: list[str] = []

        def fake_fetch(url: str) -> bytes:
            fetched.append(url)
            return _automation_zip()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cwd = root / "work" / "nested"
            cwd.mkdir(parents=True)
            home = root / "home"
            home.mkdir()
            symlink_target = root / "real-dir"
            symlink_target.mkdir()
            symlink = root / "link"
            try:
                symlink.symlink_to(symlink_target, target_is_directory=True)
            except (OSError, NotImplementedError):
                symlink = None
            cases = [
                ("filesystem root", os.path.abspath(os.sep)),
                ("current directory", "."),
                ("cwd ancestor", str(root / "work")),
                ("home directory", str(home)),
            ]
            if symlink is not None:
                cases.append(("symlink", str(symlink)))
            previous = os.getcwd()
            os.chdir(cwd)
            try:
                with patch.dict(os.environ, {"HOME": str(home)}):
                    for name, target in cases:
                        with self.subTest(name):
                            code, stdout, stderr = self._run_main(
                                ["download", "--out", target], fake_fetch
                            )
                            self.assertEqual(code, 2)
                            self.assertEqual(stdout, "")
                            self.assertTrue(stderr.strip())
                            self.assertNotIn("Traceback", stderr)
            finally:
                os.chdir(previous)
            if symlink is not None:
                self.assertTrue(symlink.is_symlink())
                self.assertTrue(symlink_target.is_dir())
            self.assertTrue((root / "work").is_dir())
            self.assertTrue(home.is_dir())

        self.assertEqual(fetched, [])

    def test_download_rejects_unsafe_version_tags(self):
        fetched: list[str] = []

        def fake_fetch(url: str) -> bytes:
            fetched.append(url)
            return _automation_zip()

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "unpacked"
            for tag in ("../evil", "a/b", "a\\b", "bad tag", "bad?tag", "bad#tag", "1..2", "."):
                with self.subTest(tag=tag):
                    code, stdout, stderr = self._run_main(
                        ["download", "--out", str(destination), "--version", tag],
                        fake_fetch,
                    )
                    self.assertEqual(code, 2)
                    self.assertEqual(stdout, "")
                    self.assertTrue(stderr.strip())
                    self.assertNotIn("Traceback", stderr)
            exists = destination.exists()

        self.assertFalse(exists)
        self.assertEqual(fetched, [])


class CliPatchTest(unittest.TestCase):
    def _cli_env(self, **updates: str) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("NOPECHA_API_KEY", None)
        env.pop("CUSTOM_NOPECHA_KEY", None)
        env.update(updates)
        return env

    def _run_cli(
        self,
        args: list[str],
        env: dict[str, str],
        stdin: str = "",
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "nopecha_extension.cli", *args],
            input=stdin,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_patch_writes_key_and_enables_captcha_types(self):
        api_key = "cli-patch-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            completed = self._run_cli(
                ["patch", str(extension_dir)],
                self._cli_env(NOPECHA_API_KEY=api_key),
            )
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            popup = (extension_dir / "popup.js").read_text(encoding="utf-8")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual(report, {"modified": ["manifest.json"], "skipped": [], "errors": []})
        self.assertNotIn(api_key, completed.stdout)
        self.assertEqual(saved["nopecha"]["key"], api_key)
        self.assertEqual(saved["key"], AUTOMATION_MANIFEST["key"])
        self.assertIs(saved["nopecha"]["enabled"], True)
        for name, value in saved["nopecha"].items():
            if name.endswith("_auto_solve") or name.endswith("_auto_open"):
                self.assertIs(value, True, name)
        self.assertEqual(popup, "apiKey: ''\n")

    def test_patch_dry_run_reports_changes_without_writing(self):
        api_key = "dry-run-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            original = manifest_path.read_bytes()
            completed = self._run_cli(
                ["patch", str(extension_dir), "--dry-run"],
                self._cli_env(NOPECHA_API_KEY=api_key),
            )
            report = json.loads(completed.stdout)
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(report["modified"], ["manifest.json"])
        self.assertEqual(report["skipped"], [])
        self.assertEqual(report["errors"], [])
        self.assertNotIn(api_key, completed.stdout)
        self.assertTrue(unchanged)

    def test_patch_second_run_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            _make_extension(extension_dir)
            env = self._cli_env(NOPECHA_API_KEY="same-key")

            first = self._run_cli(["patch", str(extension_dir)], env)
            second = self._run_cli(["patch", str(extension_dir)], env)

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout)["modified"], ["manifest.json"])
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(
            json.loads(second.stdout),
            {"modified": [], "skipped": ["manifest.json"], "errors": []},
        )

    def test_patch_supports_key_env_and_key_stdin(self):
        special_key = "O'Brien\\1"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)

            from_env = self._run_cli(
                ["patch", str(extension_dir), "--key-env", "CUSTOM_NOPECHA_KEY"],
                self._cli_env(CUSTOM_NOPECHA_KEY="from-env"),
            )
            saved_env = json.loads(manifest_path.read_text(encoding="utf-8"))
            from_stdin = self._run_cli(
                ["patch", str(extension_dir), "--key-stdin"],
                self._cli_env(),
                stdin=special_key + "\n",
            )
            saved_stdin = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(from_env.returncode, 0, from_env.stderr)
        self.assertEqual(saved_env["nopecha"]["key"], "from-env")
        self.assertNotIn("from-env", from_env.stdout)
        self.assertEqual(from_stdin.returncode, 0, from_stdin.stderr)
        self.assertEqual(saved_stdin["nopecha"]["key"], special_key)
        self.assertNotIn(special_key, from_stdin.stdout)

    def test_patch_settings_merge_into_nopecha_config(self):
        api_key = "settings-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(
                json.dumps(
                    {
                        "key": "must-not-win",
                        "disabled_hosts": ["example.com"],
                        "hcaptcha_solve_delay_time": 3000,
                        "future_option": {"nested": True},
                    }
                ),
                encoding="utf-8",
            )
            completed = self._run_cli(
                ["patch", str(extension_dir), "--settings", str(settings_path)],
                self._cli_env(NOPECHA_API_KEY=api_key),
            )
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(saved["nopecha"]["key"], api_key)
        self.assertEqual(saved["nopecha"]["disabled_hosts"], ["example.com"])
        self.assertEqual(saved["nopecha"]["hcaptcha_solve_delay_time"], 3000)
        self.assertEqual(saved["nopecha"]["future_option"], {"nested": True})
        self.assertEqual(saved["nopecha"]["keys"], [])
        self.assertEqual(saved["key"], AUTOMATION_MANIFEST["key"])
        for name, value in saved["nopecha"].items():
            if name.endswith("_auto_solve") or name.endswith("_auto_open"):
                self.assertIs(value, True, name)

    def test_patch_settings_can_disable_a_toggle_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(
                json.dumps({"recaptcha_auto_solve": False}), encoding="utf-8"
            )
            env = self._cli_env(NOPECHA_API_KEY="toggle-key")

            first = self._run_cli(
                ["patch", str(extension_dir), "--settings", str(settings_path)], env
            )
            second = self._run_cli(
                ["patch", str(extension_dir), "--settings", str(settings_path)], env
            )
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIs(saved["nopecha"]["recaptcha_auto_solve"], False)
        self.assertIs(saved["nopecha"]["hcaptcha_auto_open"], True)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(json.loads(second.stdout)["skipped"], ["manifest.json"])

    def test_patch_settings_with_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            original = manifest_path.read_bytes()
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(
                json.dumps({"disabled_hosts": ["example.com"]}), encoding="utf-8"
            )
            completed = self._run_cli(
                [
                    "patch",
                    str(extension_dir),
                    "--settings",
                    str(settings_path),
                    "--dry-run",
                ],
                self._cli_env(NOPECHA_API_KEY="dry-settings-key"),
            )
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["modified"], ["manifest.json"])
        self.assertTrue(unchanged)

    def test_patch_rejects_invalid_settings_without_writing(self):
        cases = {
            "invalid JSON": "{not json",
            "not an object": json.dumps(["disabled_hosts"]),
        }
        for name, contents in cases.items():
            with self.subTest(name):
                with tempfile.TemporaryDirectory() as tmp:
                    extension_dir = Path(tmp)
                    manifest_path = _make_extension(extension_dir)
                    original = manifest_path.read_bytes()
                    settings_path = Path(tmp) / "settings.json"
                    settings_path.write_text(contents, encoding="utf-8")
                    completed = self._run_cli(
                        ["patch", str(extension_dir), "--settings", str(settings_path)],
                        self._cli_env(NOPECHA_API_KEY="valid-key"),
                    )
                    unchanged = manifest_path.read_bytes() == original

                self.assertEqual(completed.returncode, 2)
                self.assertTrue(completed.stderr.strip())
                self.assertTrue(unchanged)

    def test_patch_missing_settings_file_fails_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            original = manifest_path.read_bytes()
            completed = self._run_cli(
                ["patch", str(extension_dir), "--settings", str(Path(tmp) / "missing.json")],
                self._cli_env(NOPECHA_API_KEY="valid-key"),
            )
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(completed.returncode, 2)
        self.assertIn("Failed to read settings file", completed.stderr)
        self.assertTrue(unchanged)

    def test_patch_missing_or_empty_key_exits_two_without_writing(self):
        for name, env, message in (
            ("missing", self._cli_env(), "NOPECHA_API_KEY"),
            ("empty", self._cli_env(NOPECHA_API_KEY=""), "api_key must be a non-empty string"),
        ):
            with self.subTest(name):
                with tempfile.TemporaryDirectory() as tmp:
                    extension_dir = Path(tmp)
                    manifest_path = _make_extension(extension_dir)
                    original = manifest_path.read_bytes()
                    completed = self._run_cli(["patch", str(extension_dir)], env)
                    unchanged = manifest_path.read_bytes() == original

                self.assertEqual(completed.returncode, 2)
                self.assertIn(message, completed.stderr)
                self.assertTrue(unchanged)

    def test_patch_does_not_accept_key_as_positional_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            original = manifest_path.read_bytes()
            completed = self._run_cli(
                ["patch", str(extension_dir), "positional-secret"],
                self._cli_env(),
            )
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(completed.returncode, 2)
        self.assertTrue(unchanged)

    def test_patch_missing_or_invalid_manifest_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_dir = Path(tmp) / "missing"
            missing_dir.mkdir()
            missing = self._run_cli(
                ["patch", str(missing_dir)],
                self._cli_env(NOPECHA_API_KEY="valid-key"),
            )

        self.assertEqual(missing.returncode, 1)
        self.assertEqual(
            json.loads(missing.stdout),
            {"modified": [], "skipped": [], "errors": ["manifest.json not found"]},
        )

        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = extension_dir / "manifest.json"
            manifest_path.write_text("{not json", encoding="utf-8")
            original = manifest_path.read_bytes()
            invalid = self._run_cli(
                ["patch", str(extension_dir)],
                self._cli_env(NOPECHA_API_KEY="valid-key"),
            )
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(invalid.returncode, 1)
        report = json.loads(invalid.stdout)
        self.assertEqual(report["modified"], [])
        self.assertTrue(report["errors"])
        self.assertTrue(unchanged)


    def test_patch_key_stdin_blank_input_exits_two_without_writing(self):
        for stdin in ("", "\n", "   \n"):
            with self.subTest(stdin=stdin):
                with tempfile.TemporaryDirectory() as tmp:
                    extension_dir = Path(tmp)
                    manifest_path = _make_extension(extension_dir)
                    original = manifest_path.read_bytes()
                    completed = self._run_cli(
                        ["patch", str(extension_dir), "--key-stdin"],
                        self._cli_env(),
                        stdin=stdin,
                    )
                    unchanged = manifest_path.read_bytes() == original

                self.assertEqual(completed.returncode, 2)
                self.assertIn("api_key must be a non-empty string", completed.stderr)
                self.assertTrue(unchanged)

    def test_patch_key_env_and_key_stdin_are_mutually_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            original = manifest_path.read_bytes()
            completed = self._run_cli(
                [
                    "patch",
                    str(extension_dir),
                    "--key-env",
                    "CUSTOM_NOPECHA_KEY",
                    "--key-stdin",
                ],
                self._cli_env(CUSTOM_NOPECHA_KEY="from-env"),
                stdin="from-stdin\n",
            )
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(completed.returncode, 2)
        self.assertIn("--key-stdin", completed.stderr)
        self.assertNotIn("Traceback", completed.stderr)
        self.assertTrue(unchanged)

    def test_patch_rejects_non_finite_settings_constants_without_writing(self):
        cases = {
            "NaN": '{"hcaptcha_solve_delay_time": NaN}',
            "Infinity": '{"hcaptcha_solve_delay_time": Infinity}',
            "negative Infinity": '{"hcaptcha_solve_delay_time": -Infinity}',
        }
        for name, contents in cases.items():
            with self.subTest(name):
                with tempfile.TemporaryDirectory() as tmp:
                    extension_dir = Path(tmp)
                    manifest_path = _make_extension(extension_dir)
                    original = manifest_path.read_bytes()
                    settings_path = Path(tmp) / "settings.json"
                    settings_path.write_text(contents, encoding="utf-8")
                    completed = self._run_cli(
                        ["patch", str(extension_dir), "--settings", str(settings_path)],
                        self._cli_env(NOPECHA_API_KEY="valid-key"),
                    )
                    unchanged = manifest_path.read_bytes() == original

                self.assertEqual(completed.returncode, 2)
                self.assertTrue(completed.stderr.strip())
                self.assertNotIn("Traceback", completed.stderr)
                self.assertTrue(unchanged)

    def test_patch_settings_serialized_compare_rewrites_int_bool_equivalents(self):
        api_key = "serialize-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest = json.loads(json.dumps(AUTOMATION_MANIFEST))
            nopecha = manifest["nopecha"]
            nopecha["key"] = api_key
            for name in list(nopecha):
                if name.endswith("_auto_solve") or name.endswith("_auto_open"):
                    nopecha[name] = True
            nopecha["custom_flag"] = 1
            nopecha["custom_off"] = 0
            manifest_path = _make_extension(extension_dir, manifest)
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(
                json.dumps({"custom_flag": True, "custom_off": False}),
                encoding="utf-8",
            )
            env = self._cli_env(NOPECHA_API_KEY=api_key)
            first = self._run_cli(
                ["patch", str(extension_dir), "--settings", str(settings_path)], env
            )
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            second = self._run_cli(
                ["patch", str(extension_dir), "--settings", str(settings_path)], env
            )

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout)["modified"], ["manifest.json"])
        self.assertIs(saved["nopecha"]["custom_flag"], True)
        self.assertIs(saved["nopecha"]["custom_off"], False)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(json.loads(second.stdout)["skipped"], ["manifest.json"])

    def test_patch_read_only_manifest_write_error_exits_one(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("mode 0o444 does not block writes when running as root")

        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir)
            original_mode = manifest_path.stat().st_mode
            original = manifest_path.read_bytes()
            manifest_path.chmod(0o444)
            try:
                completed = self._run_cli(
                    ["patch", str(extension_dir)],
                    self._cli_env(NOPECHA_API_KEY="read-only-key"),
                )
                unchanged = manifest_path.read_bytes() == original
            finally:
                manifest_path.chmod(original_mode)

        self.assertEqual(completed.returncode, 1)
        report = json.loads(completed.stdout)
        self.assertEqual(report["modified"], [])
        self.assertTrue(report["errors"])
        self.assertTrue(unchanged)

    def test_patch_diff_without_dry_run_reports_changes_and_redacts_keys(self):
        old_key = "stored-old-secret-key"
        new_key = "brand-new-secret-key"
        manifest = json.loads(json.dumps(AUTOMATION_MANIFEST))
        manifest["nopecha"]["key"] = old_key
        expected_changes = {
            "hcaptcha_auto_open": {"before": False, "after": True},
            "key": {"before": "<redacted>", "after": "<redacted>"},
            "recaptcha_auto_open": {"before": False, "after": True},
            "recaptcha_auto_solve": {"before": False, "after": True},
        }
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir, manifest)
            completed = self._run_cli(
                ["patch", str(extension_dir), "--diff"],
                self._cli_env(NOPECHA_API_KEY=new_key),
            )
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        report = json.loads(completed.stdout)
        self.assertEqual(
            report,
            {
                "modified": ["manifest.json"],
                "skipped": [],
                "errors": [],
                "changes": expected_changes,
            },
        )
        self.assertEqual(list(report["changes"]), sorted(expected_changes))
        self.assertNotIn(old_key, completed.stdout)
        self.assertNotIn(new_key, completed.stdout)
        self.assertNotIn(old_key, completed.stderr)
        self.assertNotIn(new_key, completed.stderr)
        self.assertEqual(saved["nopecha"]["key"], new_key)

    def test_patch_diff_with_dry_run_reports_exact_changes_without_writing(self):
        new_key = "dry-run-diff-secret-key"
        manifest = json.loads(json.dumps(AUTOMATION_MANIFEST))
        manifest["nopecha"].pop("key", None)
        expected_changes = {
            "disabled_hosts": {"before": [], "after": ["example.com"]},
            "future_option": {"before": None, "after": "enabled"},
            "hcaptcha_auto_open": {"before": False, "after": True},
            "key": {"before": "<unset>", "after": "<redacted>"},
            "recaptcha_auto_open": {"before": False, "after": True},
            "recaptcha_auto_solve": {"before": False, "after": True},
        }
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir, manifest)
            original = manifest_path.read_bytes()
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(
                json.dumps(
                    {
                        "disabled_hosts": ["example.com"],
                        "future_option": "enabled",
                    }
                ),
                encoding="utf-8",
            )
            completed = self._run_cli(
                [
                    "patch",
                    str(extension_dir),
                    "--dry-run",
                    "--settings",
                    str(settings_path),
                    "--diff",
                ],
                self._cli_env(NOPECHA_API_KEY=new_key),
            )
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        report = json.loads(completed.stdout)
        self.assertEqual(
            report,
            {
                "modified": ["manifest.json"],
                "skipped": [],
                "errors": [],
                "changes": expected_changes,
            },
        )
        self.assertEqual(list(report["changes"]), sorted(expected_changes))
        self.assertNotIn(new_key, completed.stdout)
        self.assertNotIn(new_key, completed.stderr)
        self.assertTrue(unchanged)

    def test_patch_diff_reports_empty_changes_when_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            _make_extension(extension_dir)
            env = self._cli_env(NOPECHA_API_KEY="already-applied-key")
            first = self._run_cli(["patch", str(extension_dir)], env)
            second = self._run_cli(["patch", str(extension_dir), "--diff"], env)

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(
            json.loads(first.stdout),
            {"modified": ["manifest.json"], "skipped": [], "errors": []},
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(
            json.loads(second.stdout),
            {
                "modified": [],
                "skipped": ["manifest.json"],
                "errors": [],
                "changes": {},
            },
        )
        self.assertNotIn("already-applied-key", second.stdout)
        self.assertNotIn("already-applied-key", second.stderr)

    def test_patch_diff_reports_empty_changes_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp) / "missing"
            extension_dir.mkdir()
            completed = self._run_cli(
                ["patch", str(extension_dir), "--diff"],
                self._cli_env(NOPECHA_API_KEY="error-secret-key"),
            )

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "modified": [],
                "skipped": [],
                "errors": ["manifest.json not found"],
                "changes": {},
            },
        )
        self.assertNotIn("error-secret-key", completed.stdout)
        self.assertNotIn("error-secret-key", completed.stderr)

    def test_patch_diff_redacts_keys_field_secrets(self):
        missing = object()
        cases = (
            ("missing -> secret", missing, ["new-list-secret"], "<unset>", "<redacted>"),
            ("none -> secret", None, ["new-list-secret"], "<unset>", "<redacted>"),
            ("empty string -> secret", "", ["new-list-secret"], "<unset>", "<redacted>"),
            ("empty list -> secret", [], ["new-list-secret"], "<unset>", "<redacted>"),
            (
                "secret -> secret",
                ["old-list-secret"],
                ["new-list-secret"],
                "<redacted>",
                "<redacted>",
            ),
            (
                "secret -> empty list",
                ["old-list-secret"],
                [],
                "<redacted>",
                "<unset>",
            ),
        )
        for name, old_keys, new_keys, expected_before, expected_after in cases:
            with self.subTest(name):
                manifest = json.loads(json.dumps(AUTOMATION_MANIFEST))
                nopecha = manifest["nopecha"]
                nopecha["key"] = "same-key"
                for field in list(nopecha):
                    if field.endswith("_auto_solve") or field.endswith("_auto_open"):
                        nopecha[field] = True
                if old_keys is missing:
                    nopecha.pop("keys", None)
                else:
                    nopecha["keys"] = old_keys
                with tempfile.TemporaryDirectory() as tmp:
                    extension_dir = Path(tmp)
                    manifest_path = _make_extension(extension_dir, manifest)
                    settings_path = Path(tmp) / "settings.json"
                    settings_path.write_text(
                        json.dumps({"keys": new_keys}), encoding="utf-8"
                    )
                    completed = self._run_cli(
                        [
                            "patch",
                            str(extension_dir),
                            "--settings",
                            str(settings_path),
                            "--diff",
                        ],
                        self._cli_env(NOPECHA_API_KEY="same-key"),
                    )
                    saved = json.loads(manifest_path.read_text(encoding="utf-8"))

                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(completed.stderr, "")
                report = json.loads(completed.stdout)
                self.assertEqual(
                    report,
                    {
                        "modified": ["manifest.json"],
                        "skipped": [],
                        "errors": [],
                        "changes": {
                            "keys": {
                                "before": expected_before,
                                "after": expected_after,
                            }
                        },
                    },
                )
                self.assertEqual(saved["nopecha"]["keys"], new_keys)
                for secret in ("old-list-secret", "new-list-secret"):
                    self.assertNotIn(secret, completed.stdout)
                    self.assertNotIn(secret, completed.stderr)

    def test_patch_diff_skips_absent_to_empty_redacted_fields(self):
        missing = object()
        cases = (
            ("keys absent -> []", missing, []),
            ("keys absent -> empty string", missing, ""),
            ("keys absent -> null", missing, None),
            ("keys [] -> empty string", [], ""),
            ("keys empty string -> []", "", []),
        )
        for name, old_keys, new_keys in cases:
            with self.subTest(name):
                manifest = json.loads(json.dumps(AUTOMATION_MANIFEST))
                nopecha = manifest["nopecha"]
                nopecha["key"] = "same-key"
                for field in list(nopecha):
                    if field.endswith("_auto_solve") or field.endswith("_auto_open"):
                        nopecha[field] = True
                if old_keys is missing:
                    nopecha.pop("keys", None)
                else:
                    nopecha["keys"] = old_keys
                with tempfile.TemporaryDirectory() as tmp:
                    extension_dir = Path(tmp)
                    manifest_path = _make_extension(extension_dir, manifest)
                    settings_path = Path(tmp) / "settings.json"
                    settings_path.write_text(
                        json.dumps({"keys": new_keys}), encoding="utf-8"
                    )
                    completed = self._run_cli(
                        [
                            "patch",
                            str(extension_dir),
                            "--settings",
                            str(settings_path),
                            "--diff",
                        ],
                        self._cli_env(NOPECHA_API_KEY="same-key"),
                    )
                    saved = json.loads(manifest_path.read_text(encoding="utf-8"))

                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(completed.stderr, "")
                self.assertEqual(
                    json.loads(completed.stdout),
                    {
                        "modified": ["manifest.json"],
                        "skipped": [],
                        "errors": [],
                        "changes": {},
                    },
                )
                self.assertEqual(saved["nopecha"]["keys"], new_keys)

    def test_nopecha_changes_skips_unset_to_unset_redacted_fields(self):
        missing = object()
        cases = (
            ({}, {"key": ""}),
            ({"key": ""}, {}),
            ({}, {"key": None}),
            ({"key": None}, {}),
            ({"key": ""}, {"key": None}),
            ({}, {"keys": []}),
            ({"keys": []}, {}),
            ({}, {"keys": ""}),
            ({"keys": ""}, {}),
            ({"keys": []}, {"keys": ""}),
        )
        for before, after in cases:
            with self.subTest(before=before, after=after):
                self.assertEqual(cli._nopecha_changes(before, after), {})
        self.assertEqual(
            cli._nopecha_changes({"key": "old-secret"}, {"key": "new-secret"}),
            {"key": {"before": "<redacted>", "after": "<redacted>"}},
        )
        self.assertEqual(
            cli._nopecha_changes({"keys": ["old-secret"]}, {"keys": ["new-secret"]}),
            {"keys": {"before": "<redacted>", "after": "<redacted>"}},
        )

    def test_patch_diff_skips_spurious_null_to_null_change(self):
        manifest = json.loads(json.dumps(AUTOMATION_MANIFEST))
        nopecha = manifest["nopecha"]
        nopecha["key"] = "same-key"
        for field in list(nopecha):
            if field.endswith("_auto_solve") or field.endswith("_auto_open"):
                nopecha[field] = True
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = _make_extension(extension_dir, manifest)
            original = manifest_path.read_bytes()
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(
                json.dumps({"future_option": None}), encoding="utf-8"
            )
            completed = self._run_cli(
                [
                    "patch",
                    str(extension_dir),
                    "--dry-run",
                    "--settings",
                    str(settings_path),
                    "--diff",
                ],
                self._cli_env(NOPECHA_API_KEY="same-key"),
            )
            unchanged = manifest_path.read_bytes() == original

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "modified": ["manifest.json"],
                "skipped": [],
                "errors": [],
                "changes": {},
            },
        )
        self.assertTrue(unchanged)

    def test_patch_diff_does_not_reread_manifest_after_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            _make_extension(extension_dir)
            original_write = cli.patcher.Nopecha._write_manifest
            original_read = cli.patcher.Nopecha._read_manifest
            state = {"written": False, "reads_after_write": 0}

            def counting_write(self, *args, **kwargs):
                result = original_write(self, *args, **kwargs)
                state["written"] = True
                return result

            def counting_read(self, *args, **kwargs):
                if state["written"]:
                    state["reads_after_write"] += 1
                return original_read(self, *args, **kwargs)

            stdout = StringIO()
            stderr = StringIO()
            env = self._cli_env(NOPECHA_API_KEY="planned-secret-key")
            with patch.dict(os.environ, env), patch.object(
                cli.patcher.Nopecha, "_write_manifest", counting_write
            ), patch.object(
                cli.patcher.Nopecha, "_read_manifest", counting_read
            ), redirect_stdout(stdout), redirect_stderr(stderr):
                code = cli.main(["patch", str(extension_dir), "--diff"])
            output = stdout.getvalue()
            error_output = stderr.getvalue()
            report = json.loads(output)

        self.assertEqual(code, 0, error_output)
        self.assertEqual(error_output, "")
        self.assertTrue(state["written"])
        self.assertEqual(state["reads_after_write"], 0)
        self.assertEqual(report["modified"], ["manifest.json"])
        self.assertEqual(
            report["changes"]["key"],
            {"before": "<unset>", "after": "<redacted>"},
        )
        self.assertNotIn("planned-secret-key", output)
        self.assertNotIn("planned-secret-key", error_output)


if __name__ == "__main__":
    unittest.main()
