from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from . import patcher

_DEFAULT_DOWNLOAD_DIR = os.path.join("extensions", "NopeCHA")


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


def _run_patch(args: argparse.Namespace) -> dict[str, list[str]]:
    api_key = patcher._validated_api_key(
        patcher._cli_api_key(args.key_stdin, args.key_env)
    )
    settings = _load_settings(args.settings) if args.settings is not None else None
    extension = patcher.Nopecha(
        api_key=api_key,
        extension_path=args.extension_dir,
        settings=settings,
    )
    if args.dry_run:
        report, updated = extension._plan_update(None)
        if updated is not None:
            report["modified"].append(patcher._MANIFEST_NAME)
        return report
    return extension.update_files()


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
