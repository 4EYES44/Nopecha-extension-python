from __future__ import annotations

import json
from pathlib import Path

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

SOLVERS = (
    "hcaptcha",
    "recaptcha",
    "awscaptcha",
    "funcaptcha",
    "geetest",
    "lemincaptcha",
    "perimeterx",
    "textcaptcha",
    "turnstile",
)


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
    settings_fields = set(NopechaSettings.__annotations__)
    assert {"key", "keys", "enabled", "disabled_hosts"}.issubset(settings_fields)
    for solver in SOLVERS:
        assert f"{solver}_auto_solve" in settings_fields
        assert f"{solver}_auto_open" in settings_fields

    assert PatchReport.__total__ is True
    assert set(PatchReport.__annotations__) == {"modified", "skipped", "errors"}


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
