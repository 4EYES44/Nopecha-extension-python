from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nopecha_extension import Nopecha


AUTOMATION_MANIFEST = {
    "nopecha": {
        "key": "",
        "keys": [],
        "enabled": True,
        "disabled_hosts": [],
        "hcaptcha_auto_solve": False,
        "hcaptcha_auto_open": False,
        "recaptcha_auto_solve": False,
        "recaptcha_auto_open": False,
        "awscaptcha_auto_solve": False,
        "awscaptcha_auto_open": False,
        "turnstile_auto_solve": False,
        "textcaptcha_auto_solve": False,
        "existing_future_key": {"nested": [1, 2]},
    },
    "name": "NopeCHA: CAPTCHA Solver",
    "manifest_version": 3,
    "key": "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKC-extension-public-key",
}


class NopechaSettingsTest(unittest.TestCase):
    def _make_extension(self, root: Path, manifest: dict | None = None) -> Path:
        manifest_path = root / "manifest.json"
        payload = json.loads(json.dumps(AUTOMATION_MANIFEST if manifest is None else manifest))
        manifest_path.write_text(json.dumps(payload), encoding="utf-8")
        return manifest_path

    def _written(self, root: Path, manifest_path: Path) -> dict:
        written = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(written["key"], AUTOMATION_MANIFEST["key"])
        return written

    def test_custom_solver_flags_override_default_auto_enable(self):
        api_key = "settings-flag-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={
                    "recaptcha_auto_solve": False,
                    "hcaptcha_auto_solve": True,
                    "hcaptcha_auto_open": True,
                    "custom_future_flag": "enabled",
                },
            )
            report = ext.update_files()
            written = self._written(extension_dir, manifest_path)

        self.assertEqual(report["modified"], ["manifest.json"])
        nopecha = written["nopecha"]
        self.assertEqual(nopecha["key"], api_key)
        self.assertIs(nopecha["enabled"], True)
        self.assertIs(nopecha["recaptcha_auto_solve"], False)
        self.assertIs(nopecha["hcaptcha_auto_solve"], True)
        self.assertIs(nopecha["hcaptcha_auto_open"], True)
        self.assertIs(nopecha["awscaptcha_auto_solve"], True)
        self.assertIs(nopecha["turnstile_auto_solve"], True)
        self.assertEqual(nopecha["custom_future_flag"], "enabled")

    def test_disabling_enabled_and_disabled_hosts_are_respected(self):
        api_key = "disabled-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={
                    "enabled": False,
                    "hcaptcha_auto_solve": False,
                    "disabled_hosts": ["example.com", "example.org"],
                },
            )
            report = ext.update_files()
            written = self._written(extension_dir, manifest_path)

        self.assertEqual(report["modified"], ["manifest.json"])
        nopecha = written["nopecha"]
        self.assertEqual(nopecha["key"], api_key)
        self.assertIs(nopecha["enabled"], False)
        self.assertIs(nopecha["hcaptcha_auto_solve"], False)
        self.assertIs(nopecha["recaptcha_auto_solve"], True)
        self.assertEqual(nopecha["disabled_hosts"], ["example.com", "example.org"])

    def test_unknown_existing_and_new_settings_keys_are_preserved(self):
        api_key = "future-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={"future_setting": {"mode": "aggressive", "retries": 3}},
            )
            ext.update_files()
            written = self._written(extension_dir, manifest_path)

        nopecha = written["nopecha"]
        self.assertEqual(nopecha["existing_future_key"], {"nested": [1, 2]})
        self.assertEqual(nopecha["future_setting"], {"mode": "aggressive", "retries": 3})
        self.assertEqual(nopecha["keys"], [])

    def test_update_files_is_idempotent_with_settings(self):
        api_key = "idempotent-settings-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={
                    "enabled": False,
                    "hcaptcha_auto_solve": False,
                    "disabled_hosts": ["example.com"],
                    "future_list": [1, {"a": True}],
                },
            )
            first = ext.update_files()
            after_first = manifest_path.read_bytes()
            mtime = manifest_path.stat().st_mtime_ns
            second = ext.update_files()
            third = ext.update_files(api_key=api_key)

            self.assertEqual(manifest_path.read_bytes(), after_first)
            self.assertEqual(manifest_path.stat().st_mtime_ns, mtime)

        self.assertEqual(first["modified"], ["manifest.json"])
        self.assertEqual(second["modified"], [])
        self.assertEqual(second["skipped"], ["manifest.json"])
        self.assertEqual(third["modified"], [])
        self.assertEqual(third["skipped"], ["manifest.json"])

    def test_explicit_enable_flags_become_idempotent_after_first_write(self):
        api_key = "idempotent-enable-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={"hcaptcha_auto_solve": True, "disabled_hosts": ["example.com"]},
            )
            first = ext.update_files()
            second = ext.update_files()
            self.assertEqual(manifest_path.is_file(), True)

        self.assertEqual(first["modified"], ["manifest.json"])
        self.assertEqual(second["skipped"], ["manifest.json"])

    def test_api_key_wins_over_settings_key_and_top_level_key_is_untouched(self):
        api_key = "real-api-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={"key": "ignored-settings-key"},
            )
            ext.update_files()
            written = self._written(extension_dir, manifest_path)

        self.assertEqual(written["nopecha"]["key"], api_key)
        self.assertEqual(written["key"], AUTOMATION_MANIFEST["key"])

    def test_settings_mapping_is_copied_and_isolated(self):
        api_key = "copy-key"
        settings = {
            "disabled_hosts": ["example.com"],
            "future_nested": {"list": [1, 2]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings=settings,
            )
            settings["disabled_hosts"].append("mutated.com")
            settings["future_nested"]["list"].append(3)
            settings["new_key"] = True
            ext.update_files()
            written = self._written(extension_dir, manifest_path)

        nopecha = written["nopecha"]
        self.assertEqual(nopecha["disabled_hosts"], ["example.com"])
        self.assertEqual(nopecha["future_nested"], {"list": [1, 2]})
        self.assertNotIn("new_key", nopecha)
        self.assertEqual(ext.settings["disabled_hosts"], ["example.com"])

    def test_settings_change_after_key_only_patch_rewrites_manifest(self):
        api_key = "settings-later-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            first = Nopecha(api_key=api_key, extension_path=extension_dir)
            self.assertEqual(first.update_files()["modified"], ["manifest.json"])
            second = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={"disabled_hosts": ["example.com"]},
            )
            report = second.update_files()
            written = self._written(extension_dir, manifest_path)

        self.assertEqual(report["modified"], ["manifest.json"])
        self.assertEqual(written["nopecha"]["disabled_hosts"], ["example.com"])

    def test_invalid_settings_type_raises_type_error(self):
        rejected = ["not-a-mapping", 123, True, ["a"], ("a", "b"), b"bytes"]
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            original = manifest_path.read_bytes()
            for settings in rejected:
                with self.subTest(settings=settings):
                    with self.assertRaises(TypeError):
                        Nopecha(
                            api_key="valid-key",
                            extension_path=extension_dir,
                            settings=settings,
                        )
                    self.assertEqual(manifest_path.read_bytes(), original)

    def test_invalid_settings_values_raise_with_settings_in_message(self):
        circular: dict = {}
        circular["self"] = circular
        rejected = [
            (TypeError, {"bad_set": {"a", "b"}}),
            (ValueError, {"ratio": float("nan")}),
            (ValueError, {"loop": circular}),
            (TypeError, {1: "value"}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            original = manifest_path.read_bytes()
            for error_type, settings in rejected:
                with self.subTest(settings=settings):
                    with self.assertRaises(error_type) as ctx:
                        Nopecha(
                            api_key="valid-key",
                            extension_path=extension_dir,
                            settings=settings,
                        )
                    self.assertIn("settings", str(ctx.exception))
                    self.assertEqual(manifest_path.read_bytes(), original)

    def test_quick_patch_file_applies_settings_and_is_idempotent(self):
        api_key = "quick-settings-key"
        with tempfile.TemporaryDirectory() as tmp:
            extension_dir = Path(tmp)
            manifest_path = self._make_extension(extension_dir)
            ext = Nopecha(
                api_key=api_key,
                extension_path=extension_dir,
                settings={"enabled": False, "disabled_hosts": ["example.com"]},
            )
            self.assertTrue(ext.quick_patch_file("manifest.json"))
            written = self._written(extension_dir, manifest_path)
            compact = json.dumps(written, separators=(",", ":"))
            manifest_path.write_text(compact, encoding="utf-8")
            compact_bytes = manifest_path.read_bytes()
            self.assertTrue(ext.quick_patch_file("manifest.json"))
            self.assertEqual(manifest_path.read_bytes(), compact_bytes)

        self.assertEqual(written["nopecha"]["key"], api_key)
        self.assertIs(written["nopecha"]["enabled"], False)
        self.assertEqual(written["nopecha"]["disabled_hosts"], ["example.com"])


if __name__ == "__main__":
    unittest.main()
