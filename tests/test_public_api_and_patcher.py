from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, get_type_hints

import pytest

import nopecha_extension
import nopecha_extension.patcher as patcher
from nopecha_extension import Nopecha, NopechaSettings, PatchReport

MANIFEST = {
    "nopecha": {
        "key": "",
        "keys": [],
        "enabled": False,
        "disabled_hosts": [],
        "hcaptcha_auto_solve": False,
        "hcaptcha_auto_open": False,
        "recaptcha_auto_solve": False,
        "recaptcha_auto_open": False,
    },
    "name": "NopeCHA: CAPTCHA Solver",
    "manifest_version": 3,
    "key": "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKC-extension-public-key",
}

SETTINGS_FIELDS = {
    "_version",
    "key",
    "keys",
    "enabled",
    "disabled_hosts",
    "input_method",
    "hook_method",
    "mouse_speed",
    "mouse_visualization",
    "awscaptcha_auto_open",
    "awscaptcha_auto_solve",
    "awscaptcha_solve_delay_time",
    "awscaptcha_solve_delay",
    "geetest_auto_open",
    "geetest_auto_solve",
    "geetest_solve_delay_time",
    "geetest_solve_delay",
    "funcaptcha_auto_open",
    "funcaptcha_auto_solve",
    "funcaptcha_solve_delay_time",
    "funcaptcha_solve_delay",
    "hcaptcha_auto_open",
    "hcaptcha_auto_solve",
    "hcaptcha_solve_delay_time",
    "hcaptcha_solve_delay",
    "lemincaptcha_auto_open",
    "lemincaptcha_auto_solve",
    "lemincaptcha_solve_delay_time",
    "lemincaptcha_solve_delay",
    "perimeterx_auto_solve",
    "perimeterx_solve_delay_time",
    "perimeterx_solve_delay",
    "recaptcha_auto_open",
    "recaptcha_auto_solve",
    "recaptcha_solve_delay_time",
    "recaptcha_solve_delay",
    "textcaptcha_auto_solve",
    "textcaptcha_image_selector",
    "textcaptcha_input_selector",
    "textcaptcha_math_expression",
    "textcaptcha_solve_delay_time",
    "textcaptcha_solve_delay",
    "turnstile_auto_solve",
    "turnstile_solve_delay_time",
    "turnstile_solve_delay",
}


def _write_extension(root: Path, manifest: dict | None = None) -> Path:
    manifest_path = root / "manifest.json"
    manifest_path.write_text(
        json.dumps(MANIFEST if manifest is None else manifest),
        encoding="utf-8",
    )
    return manifest_path


def test_public_exports_and_py_typed_marker():
    assert set(nopecha_extension.__all__) == {"Nopecha", "NopechaSettings", "PatchReport"}
    assert {"Nopecha", "NopechaSettings", "PatchReport"}.issubset(set(patcher.__all__))
    assert nopecha_extension.Nopecha is patcher.Nopecha
    assert nopecha_extension.NopechaSettings is patcher.NopechaSettings
    assert nopecha_extension.PatchReport is patcher.PatchReport
    assert (Path(nopecha_extension.__file__).resolve().parent / "py.typed").is_file()


def test_typed_dict_exports_cover_manifest_settings_and_report():
    assert NopechaSettings.__total__ is False
    settings_hints = get_type_hints(NopechaSettings)
    assert set(settings_hints) == SETTINGS_FIELDS
    assert len(settings_hints) == 45
    assert settings_hints["keys"] == List[str]
    assert settings_hints["disabled_hosts"] == List[str]
    assert settings_hints["_version"] is int
    assert settings_hints["input_method"] is str
    assert settings_hints["hook_method"] is str
    assert settings_hints["mouse_speed"] is str
    assert settings_hints["mouse_visualization"] is bool
    assert settings_hints["hcaptcha_auto_solve"] is bool
    assert settings_hints["hcaptcha_solve_delay"] is bool
    assert settings_hints["hcaptcha_solve_delay_time"] is int
    assert settings_hints["textcaptcha_image_selector"] is str
    assert settings_hints["textcaptcha_input_selector"] is str
    assert settings_hints["textcaptcha_math_expression"] is bool
    assert settings_hints["turnstile_solve_delay_time"] is int

    assert PatchReport.__total__ is True
    assert get_type_hints(PatchReport) == {
        "modified": List[str],
        "skipped": List[str],
        "errors": List[str],
    }


def test_update_sets_nopecha_key_preserves_top_level_key_and_round_trips_json(tmp_path):
    manifest_path = _write_extension(tmp_path)
    api_key = "O'Brien\\1 \"quoted\" key"

    report = Nopecha(api_key=api_key, extension_path=tmp_path).update_files()

    written = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert report == {"modified": ["manifest.json"], "skipped": [], "errors": []}
    assert written["nopecha"]["key"] == api_key
    assert written["key"] == MANIFEST["key"]


def test_patching_twice_is_a_noop(tmp_path):
    manifest_path = _write_extension(tmp_path)
    ext = Nopecha(api_key="twice-key", extension_path=tmp_path)

    first = ext.update_files()
    after_first = manifest_path.read_bytes()
    os.utime(manifest_path, (1_000_000_000, 1_000_000_000))
    modified_at = manifest_path.stat().st_mtime_ns
    second = ext.update_files()

    assert first["modified"] == ["manifest.json"]
    assert second == {"modified": [], "skipped": ["manifest.json"], "errors": []}
    assert manifest_path.read_bytes() == after_first
    assert manifest_path.stat().st_mtime_ns == modified_at


def test_load_returns_the_user_extension_path(tmp_path, monkeypatch):
    _write_extension(tmp_path)
    ext = Nopecha(api_key="load-key", extension_path=tmp_path)

    def fail_download() -> None:
        raise AssertionError("download() must not be called for a user extension_path")

    monkeypatch.setattr(ext, "download", fail_download)

    assert ext.load(with_command_line_option=False) == str(tmp_path)
    assert ext.load() == f"--load-extension={tmp_path}"


@pytest.mark.parametrize("api_key", ["", "   ", "\n\t", None])
def test_empty_or_none_constructor_keys_raise(tmp_path, api_key):
    _write_extension(tmp_path)

    with pytest.raises(ValueError):
        Nopecha(api_key=api_key, extension_path=tmp_path)


@pytest.mark.parametrize("api_key", ["", "   ", "\n\t"])
def test_update_files_rejects_empty_keys_without_writing(tmp_path, api_key):
    manifest_path = _write_extension(tmp_path)
    original = manifest_path.read_bytes()
    ext = Nopecha(api_key="valid-key", extension_path=tmp_path)

    with pytest.raises(ValueError):
        ext.update_files(api_key=api_key)

    assert manifest_path.read_bytes() == original
