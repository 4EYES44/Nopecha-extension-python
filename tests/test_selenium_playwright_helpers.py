from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from nopecha_extension import Nopecha


AUTOMATION_MANIFEST = {
    "nopecha": {
        "key": "",
        "enabled": True,
        "hcaptcha_auto_solve": False,
        "recaptcha_auto_open": False,
    },
    "name": "NopeCHA: CAPTCHA Solver",
    "version": "0.6.1",
    "version_name": "v0.6.1",
    "manifest_version": 3,
    "key": "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKC-extension-public-key",
}


class FakeChromeOptions:
    def __init__(self, arguments: list[str] | None = None) -> None:
        self.arguments = list(arguments or [])

    def add_argument(self, argument: str) -> FakeChromeOptions:
        self.arguments.append(argument)
        return self


@contextmanager
def _in_temp_cwd():
    with tempfile.TemporaryDirectory() as tmp:
        previous = os.getcwd()
        os.chdir(tmp)
        try:
            yield tmp
        finally:
            os.chdir(previous)


def _make_extension(root: Path, manifest: dict | None = None) -> Path:
    manifest_path = root / "manifest.json"
    payload = AUTOMATION_MANIFEST if manifest is None else manifest
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    (root / "popup.js").write_text("apiKey: ''\n", encoding="utf-8")
    return manifest_path


def _automation_zip() -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("manifest.json", json.dumps(AUTOMATION_MANIFEST))
        archive.writestr("popup.js", "apiKey: ''\n")
    return buf.getvalue()


class SeleniumPlaywrightHelpersTest(unittest.TestCase):
    def _assert_manifest_patched(self, manifest_path: Path, api_key: str) -> None:
        written = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(written["nopecha"]["key"], api_key)
        self.assertEqual(written["key"], AUTOMATION_MANIFEST["key"])
        self.assertIs(written["nopecha"]["enabled"], True)
        self.assertIs(written["nopecha"]["hcaptcha_auto_solve"], True)
        self.assertIs(written["nopecha"]["recaptcha_auto_open"], True)

    def test_selenium_options_adds_flags_for_patched_absolute_path_and_returns_same_options(self):
        api_key = "selenium-helper-key"
        with _in_temp_cwd() as tmp:
            extension_dir = Path(tmp) / "unpacked"
            extension_dir.mkdir()
            manifest_path = _make_extension(extension_dir)
            ext = Nopecha(api_key=api_key, extension_path="unpacked")
            options = FakeChromeOptions(["--start-maximized"])

            returned = ext.selenium_options(options)

            expected_dir = os.path.abspath("unpacked")
            expected_arguments = [
                "--start-maximized",
                f"--disable-extensions-except={expected_dir}",
                f"--load-extension={expected_dir}",
            ]
            self.assertIs(returned, options)
            self.assertEqual(options.arguments, expected_arguments)
            self.assertTrue(os.path.isabs(expected_dir))
            self._assert_manifest_patched(manifest_path, api_key)
            self.assertEqual(
                (extension_dir / "popup.js").read_text(encoding="utf-8"),
                "apiKey: ''\n",
            )

    def test_playwright_args_returns_flags_for_patched_absolute_path(self):
        api_key = "playwright-helper-key"
        with _in_temp_cwd() as tmp:
            extension_dir = Path(tmp) / "unpacked"
            extension_dir.mkdir()
            manifest_path = _make_extension(extension_dir)
            ext = Nopecha(api_key=api_key, extension_path="unpacked")

            args = ext.playwright_args()

            expected_dir = os.path.abspath("unpacked")
            self.assertEqual(
                args,
                [
                    f"--disable-extensions-except={expected_dir}",
                    f"--load-extension={expected_dir}",
                ],
            )
            self.assertTrue(os.path.isabs(expected_dir))
            self._assert_manifest_patched(manifest_path, api_key)
            self.assertEqual(
                (extension_dir / "popup.js").read_text(encoding="utf-8"),
                "apiKey: ''\n",
            )

    def test_helpers_download_and_patch_cached_automation_build(self):
        api_key = "cached-build-key"
        zips = [_automation_zip()]

        for helper in ("selenium_options", "playwright_args"):
            with self.subTest(helper=helper):
                with _in_temp_cwd():
                    fetched: list[str] = []

                    def fake_fetch_bytes(url: str) -> bytes:
                        fetched.append(url)
                        return zips[0]

                    with patch(
                        "nopecha_extension.patcher._fetch_bytes", fake_fetch_bytes
                    ), patch(
                        "nopecha_extension.patcher._fetch_json",
                        return_value={"tag_name": "0.6.1"},
                    ):
                        ext = Nopecha(api_key=api_key)
                        expected_dir = ext.extension_absolute_path
                        if helper == "selenium_options":
                            options = FakeChromeOptions()
                            returned = ext.selenium_options(options)
                            self.assertIs(returned, options)
                            args = options.arguments
                        else:
                            args = ext.playwright_args()
                        manifest_path = Path(expected_dir) / "manifest.json"
                        self._assert_manifest_patched(manifest_path, api_key)
                        self.assertEqual(
                            args,
                            [
                                f"--disable-extensions-except={expected_dir}",
                                f"--load-extension={expected_dir}",
                            ],
                        )
                        self.assertTrue(os.path.isabs(expected_dir))
                        self.assertEqual(len(fetched), 1)
                        self.assertIn("chromium_automation.zip", fetched[0])

    def test_helpers_raise_when_manifest_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            ext = Nopecha(api_key="missing-manifest-key", extension_path=tmp)

            def fail_download() -> None:
                raise AssertionError("download() must not be called")

            ext.download = fail_download
            options = FakeChromeOptions()
            with self.assertRaises(FileNotFoundError):
                ext.selenium_options(options)
            self.assertEqual(options.arguments, [])
            with self.assertRaises(FileNotFoundError):
                ext.playwright_args()

    def test_helpers_do_not_import_selenium_or_playwright(self):
        api_key = "no-driver-import-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            _make_extension(extension_dir)
            ext = Nopecha(api_key=api_key, extension_path=extension_dir)
            with patch.dict(sys.modules, {"selenium": None, "playwright": None}):
                options = FakeChromeOptions()
                returned = ext.selenium_options(options)
                args = ext.playwright_args()

        self.assertIs(returned, options)
        self.assertEqual(
            options.arguments,
            [
                f"--disable-extensions-except={ext.extension_absolute_path}",
                f"--load-extension={ext.extension_absolute_path}",
            ],
        )
        self.assertEqual(
            args,
            [
                f"--disable-extensions-except={ext.extension_absolute_path}",
                f"--load-extension={ext.extension_absolute_path}",
            ],
        )

    def test_selenium_options_merges_existing_extension_flags(self):
        api_key = "merge-flags-key"
        with _in_temp_cwd() as tmp:
            extension_dir = Path(tmp) / "unpacked"
            extension_dir.mkdir()
            manifest_path = _make_extension(extension_dir)
            ext = Nopecha(api_key=api_key, extension_path="unpacked")
            options = FakeChromeOptions(
                [
                    "--start-maximized",
                    "--load-extension=/old/a,/old/b",
                    "--disable-extensions-except=/old/a",
                ]
            )

            ext.selenium_options(options)

            expected_dir = ext.extension_absolute_path
            self.assertEqual(
                options.arguments,
                [
                    "--start-maximized",
                    f"--load-extension=/old/a,/old/b,{expected_dir}",
                    f"--disable-extensions-except=/old/a,/old/b,{expected_dir}",
                ],
            )
            self._assert_manifest_patched(manifest_path, api_key)

    def test_selenium_options_is_idempotent(self):
        api_key = "idempotent-key"
        with _in_temp_cwd() as tmp:
            extension_dir = Path(tmp) / "unpacked"
            extension_dir.mkdir()
            _make_extension(extension_dir)
            ext = Nopecha(api_key=api_key, extension_path="unpacked")
            options = FakeChromeOptions(["--start-maximized"])

            ext.selenium_options(options)
            first = list(options.arguments)
            ext.selenium_options(options)

            self.assertEqual(options.arguments, first)
            self.assertEqual(
                options.arguments,
                [
                    "--start-maximized",
                    f"--disable-extensions-except={ext.extension_absolute_path}",
                    f"--load-extension={ext.extension_absolute_path}",
                ],
            )

    def test_selenium_options_rejects_invalid_options_before_load(self):
        api_key = "invalid-options-key"
        with _in_temp_cwd() as tmp:
            extension_dir = Path(tmp) / "unpacked"
            extension_dir.mkdir()
            manifest_path = _make_extension(extension_dir)
            original_manifest = manifest_path.read_text(encoding="utf-8")
            ext = Nopecha(api_key=api_key, extension_path="unpacked")
            invalid_options = [None, object()]
            non_callable = FakeChromeOptions()
            non_callable.add_argument = None
            invalid_options.append(non_callable)

            with patch.object(ext, "download", side_effect=AssertionError("download must not be called")), patch.object(
                ext, "load", side_effect=AssertionError("load must not be called")
            ):
                for options in invalid_options:
                    with self.subTest(options=options):
                        with self.assertRaisesRegex(
                            TypeError,
                            "options must provide a callable add_argument\\(argument\\) method",
                        ):
                            ext.selenium_options(options)
            self.assertEqual(manifest_path.read_text(encoding="utf-8"), original_manifest)


if __name__ == "__main__":
    unittest.main()
