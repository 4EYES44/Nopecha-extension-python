from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from . import patcher

_DEFAULT_DOWNLOAD_DIR = os.path.join("extensions", "NopeCHA")
_REDACTED = "<redacted>"
_UNSET = "<unset>"
_REDACTED_FIELDS = frozenset({"key"})


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nopecha-extension",
        description="Download and patch the NopeCHA Automation Build.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    download_parser = subparsers.add_parser(
        "download",
        help="Download and extract the Automation Build zip",
    )
    download_parser.add_argument(
        "--out",
        default=_DEFAULT_DOWNLOAD_DIR,
        metavar="DIR",
        help=f"Destination directory (default: {_DEFAULT_DOWNLOAD_DIR})",
    )
    download_parser.add_argument(
        "--version",
        default=None,
        metavar="TAG",
        help="Release tag to download (default: latest)",
    )
    download_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing non-empty directory that is not an unpacked extension",
    )

    patch_parser = subparsers.add_parser(
        "patch",
        help="Write an API key and optional settings into manifest.json",
    )
    patch_parser.add_argument(
        "extension_dir",
        help="Path to the unpacked Automation Build directory",
    )
    key_source = patch_parser.add_mutually_exclusive_group()
    key_source.add_argument(
        "--key-env",
        default="NOPECHA_API_KEY",
        help="Environment variable holding the API key (default: NOPECHA_API_KEY)",
    )
    key_source.add_argument(
        "--key-stdin",
        action="store_true",
        help="Read the API key from stdin",
    )
    patch_parser.add_argument(
        "--settings",
        default=None,
        metavar="FILE",
        help="JSON file merged into manifest['nopecha']",
    )
    patch_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report changes without writing manifest.json",
    )
    patch_parser.add_argument(
        "--diff",
        action="store_true",
        help=(
            "Include changed manifest['nopecha'] fields in the JSON report "
            '(the key field is redacted)'
        ),
    )
    return parser


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"Invalid JSON constant: {value}")


def _load_settings(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            settings = json.load(handle, parse_constant=_reject_json_constant)
    except OSError as exc:
        raise ValueError(f"Failed to read settings file {path}: {exc}") from exc
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Settings file {path} is not valid JSON: {exc}") from exc
    if not isinstance(settings, dict):
        raise ValueError("Settings file must contain a JSON object")
    return settings


def _run_download(args: argparse.Namespace) -> dict[str, Any]:
    destination = patcher.download_automation_build(
        args.out, args.version, force=args.force
    )
    version = ""
    if isinstance(args.version, str):
        version = patcher._normalized_version(args.version)
    return {"downloaded": destination, "version": version or "latest"}


def _json_values_equal(left: Any, right: Any) -> bool:
    try:
        return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
            right, sort_keys=True, allow_nan=False
        )
    except (TypeError, ValueError):
        return left == right


def _redacted_field_value(value: Any) -> str:
    if value is None or value == "":
        return _UNSET
    return _REDACTED


def _nopecha_changes(before: Any, after: Any) -> dict[str, dict[str, Any]]:
    old = before if isinstance(before, dict) else {}
    new = after if isinstance(after, dict) else {}
    changes: dict[str, dict[str, Any]] = {}
    for name in sorted(set(old) | set(new)):
        old_present = name in old
        new_present = name in new
        old_value = old.get(name)
        new_value = new.get(name)
        if old_present == new_present and _json_values_equal(old_value, new_value):
            continue
        if name in _REDACTED_FIELDS:
            changes[name] = {
                "before": _redacted_field_value(old_value) if old_present else _UNSET,
                "after": _redacted_field_value(new_value) if new_present else _UNSET,
            }
        else:
            changes[name] = {
                "before": old_value if old_present else None,
                "after": new_value if new_present else None,
            }
    return changes


def _read_manifest_quietly(extension: patcher.Nopecha) -> dict[str, Any] | None:
    try:
        return extension._read_manifest(patcher._MANIFEST_NAME)
    except patcher._MANIFEST_READ_ERRORS:
        return None


def _nopecha_settings_from(manifest: dict[str, Any] | None) -> Any:
    if not isinstance(manifest, dict):
        return None
    return manifest.get("nopecha")


def _run_patch(args: argparse.Namespace) -> dict[str, Any]:
    api_key = patcher._validated_api_key(
        patcher._cli_api_key(args.key_stdin, args.key_env)
    )
    settings = _load_settings(args.settings) if args.settings is not None else None
    extension = patcher.Nopecha(
        api_key=api_key,
        extension_path=args.extension_dir,
        settings=settings,
    )
    before_manifest = (
        _read_manifest_quietly(extension) if args.diff else None
    )
    updated: dict[str, Any] | None = None
    if args.dry_run:
        report, updated = extension._plan_update(None)
        if updated is not None:
            report["modified"].append(patcher._MANIFEST_NAME)
    else:
        report = extension.update_files()
    if not args.diff:
        return report
    changes: dict[str, dict[str, Any]] = {}
    if not report["errors"]:
        if args.dry_run:
            if updated is not None:
                changes = _nopecha_changes(
                    _nopecha_settings_from(before_manifest),
                    updated.get("nopecha"),
                )
        elif report["modified"]:
            after_manifest = _read_manifest_quietly(extension)
            changes = _nopecha_changes(
                _nopecha_settings_from(before_manifest),
                _nopecha_settings_from(after_manifest),
            )
    output: dict[str, Any] = dict(report)
    output["changes"] = changes
    return output


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "download":
            report = _run_download(args)
        else:
            report = _run_patch(args)
    except patcher.AutomationBuildExtractError as exc:
        print(exc, file=sys.stderr)
        return 1
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    except OSError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 1 if report.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
