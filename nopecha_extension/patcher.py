from __future__ import annotations

import argparse
import copy
import json
import math
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Mapping
from io import BytesIO
from typing import Any, List, Protocol, TypedDict, TypeVar
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

import requests

from chrome_extension_python import Extension, File, relative_path

__all__ = ["Nopecha", "NopechaSettings", "PatchReport", "main"]

_MANIFEST_NAME = "manifest.json"
_API_KEY_ENV_VAR = "NOPECHA_API_KEY"
_MANIFEST_READ_ERRORS = (OSError, UnicodeError, json.JSONDecodeError, TypeError)
_AUTOMATION_ZIP_LATEST = (
    "https://github.com/NopeCHALLC/nopecha-extension/releases/latest/download/"
    "chromium_automation.zip"
)
_AUTOMATION_ZIP_TAG = (
    "https://github.com/NopeCHALLC/nopecha-extension/releases/download/"
    "{tag}/chromium_automation.zip"
)
_LATEST_RELEASE_API = (
    "https://api.github.com/repos/NopeCHALLC/nopecha-extension/releases/latest"
)
_VERSION_TAG_FORBIDDEN = frozenset("/\\?#")
_REQUEST_TIMEOUT_SECONDS = 60
_MAX_HTTP_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 0.2
_RETRYABLE_STATUS_CODES = frozenset({429})
_RETRYABLE_NETWORK_ERRORS = (
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
)
_REQUEST_RETRY_ERRORS = _RETRYABLE_NETWORK_ERRORS + (
    requests.exceptions.HTTPError,
)
_MAX_RETRY_AFTER_SECONDS = 60
_API_HOST = "api.github.com"
_GITHUB_TOKEN_ENV_VARS = ("GITHUB_TOKEN", "GH_TOKEN")
_USER_AGENT = "nopecha-extension-python"


class AutomationBuildExtractError(ValueError):
    """Raised when the downloaded Automation Build archive is corrupt or unsafe."""


class NopechaSettings(TypedDict, total=False):
    """Known fields in the ``manifest["nopecha"]`` settings object.

    Mirrors the Automation Build v0.6.1 schema. Cast the manifest settings
    dict when you want type-checked access::

        from typing import Any, cast

        from nopecha_extension import NopechaSettings

        manifest: dict[str, Any] = ...
        settings = cast(NopechaSettings, manifest["nopecha"])
        key = settings["key"]
    """

    _version: int
    key: str
    keys: List[str]
    enabled: bool
    disabled_hosts: List[str]
    input_method: str
    hook_method: str
    mouse_speed: str
    mouse_visualization: bool
    awscaptcha_auto_open: bool
    awscaptcha_auto_solve: bool
    awscaptcha_solve_delay_time: int
    awscaptcha_solve_delay: bool
    geetest_auto_open: bool
    geetest_auto_solve: bool
    geetest_solve_delay_time: int
    geetest_solve_delay: bool
    funcaptcha_auto_open: bool
    funcaptcha_auto_solve: bool
    funcaptcha_solve_delay_time: int
    funcaptcha_solve_delay: bool
    hcaptcha_auto_open: bool
    hcaptcha_auto_solve: bool
    hcaptcha_solve_delay_time: int
    hcaptcha_solve_delay: bool
    lemincaptcha_auto_open: bool
    lemincaptcha_auto_solve: bool
    lemincaptcha_solve_delay_time: int
    lemincaptcha_solve_delay: bool
    perimeterx_auto_solve: bool
    perimeterx_solve_delay_time: int
    perimeterx_solve_delay: bool
    recaptcha_auto_open: bool
    recaptcha_auto_solve: bool
    recaptcha_solve_delay_time: int
    recaptcha_solve_delay: bool
    textcaptcha_auto_solve: bool
    textcaptcha_image_selector: str
    textcaptcha_input_selector: str
    textcaptcha_math_expression: bool
    textcaptcha_solve_delay_time: int
    textcaptcha_solve_delay: bool
    turnstile_auto_solve: bool
    turnstile_solve_delay_time: int
    turnstile_solve_delay: bool


class PatchReport(TypedDict):
    """Result of patching the Automation Build manifest."""

    modified: List[str]
    skipped: List[str]
    errors: List[str]


def http_get(url: str, **kwargs: Any) -> Any:
    """Perform an HTTP GET through ``requests.get`` (kept patchable for tests)."""
    return requests.get(url, **kwargs)


def _is_github_api_url(url: str) -> bool:
    try:
        hostname = urlsplit(url).hostname
    except ValueError:
        return False
    return (hostname or "").lower() == _API_HOST


def _github_token() -> str | None:
    for name in _GITHUB_TOKEN_ENV_VARS:
        token = os.environ.get(name)
        if isinstance(token, str) and token.strip() != "":
            return token.strip()
    return None


def _request_headers(url: str) -> dict[str, str]:
    headers = {"User-Agent": _USER_AGENT}
    if _is_github_api_url(url):
        token = _github_token()
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
    return headers


def _response_status_code(response: object, fallback: object = None) -> int | None:
    for candidate in (response, fallback):
        status = getattr(candidate, "status_code", None)
        if isinstance(status, int):
            return status
    return None


def _is_http_error_status(status: int | None) -> bool:
    return isinstance(status, int) and status >= 400


def _is_retryable_status_code(status: int | None) -> bool:
    return status in _RETRYABLE_STATUS_CODES or (
        isinstance(status, int) and 500 <= status < 600
    )


def _retry_after_seconds(response: object) -> float | None:
    headers = getattr(response, "headers", None)
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return None
    value = getter("Retry-After")
    if value is None:
        value = getter("retry-after")
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, float(_MAX_RETRY_AFTER_SECONDS))


def _sleep_before_retry(attempt: int, retry_after: float | None = None) -> None:
    if retry_after is not None:
        time.sleep(retry_after)
    else:
        time.sleep(_RETRY_BACKOFF_SECONDS * (2 ** attempt))


def _request_with_retry(url: str) -> Any:
    headers = _request_headers(url)
    for attempt in range(_MAX_HTTP_ATTEMPTS):
        last_attempt = attempt + 1 >= _MAX_HTTP_ATTEMPTS
        response: Any = None
        try:
            response = http_get(
                url, timeout=_REQUEST_TIMEOUT_SECONDS, headers=headers
            )
            response.raise_for_status()
            status = _response_status_code(response)
            if _is_http_error_status(status):
                raise requests.exceptions.HTTPError(
                    f"HTTP {status} for {url}", response=response
                )
            return response
        except _REQUEST_RETRY_ERRORS as exc:
            if isinstance(exc, requests.exceptions.HTTPError):
                status = _response_status_code(exc.response, response)
                if (
                    not _is_http_error_status(status)
                    or not _is_retryable_status_code(status)
                    or last_attempt
                ):
                    raise
                source = exc.response if exc.response is not None else response
                retry_after = (
                    _retry_after_seconds(source) if status == 429 else None
                )
            else:
                if last_attempt:
                    raise
                retry_after = None
            _sleep_before_retry(attempt, retry_after)
    raise AssertionError("HTTP retry loop exited without returning a response")


def _fetch_bytes(url: str) -> bytes:
    response = _request_with_retry(url)
    return response.content


def _fetch_json(url: str) -> dict[str, Any]:
    response = _request_with_retry(url)
    payload = response.json()
    if not isinstance(payload, dict):
        raise TypeError("GitHub release response must be a JSON object")
    return payload


def _normalized_version(value: str) -> str:
    return value.strip().lstrip("vV")


def _latest_release_tag() -> str:
    tag = _fetch_json(_LATEST_RELEASE_API).get("tag_name")
    if not isinstance(tag, str) or tag.strip() == "":
        raise ValueError("GitHub latest release is missing tag_name")
    return tag.strip()


def _extract_zip(payload: bytes, dest: str) -> None:
    dest = os.path.abspath(dest)
    try:
        archive = ZipFile(BytesIO(payload))
    except BadZipFile as exc:
        raise AutomationBuildExtractError(
            "Automation Build download is not a valid zip"
        ) from exc
    try:
        with archive:
            for info in archive.infolist():
                target = os.path.abspath(os.path.join(dest, info.filename))
                if target != dest and not target.startswith(dest + os.sep):
                    raise AutomationBuildExtractError(
                        f"unsafe path in Automation Build zip: {info.filename}"
                    )
            archive.extractall(dest)
    except AutomationBuildExtractError:
        raise
    except Exception as exc:
        raise AutomationBuildExtractError(
            f"Failed to extract Automation Build zip: {exc}"
        ) from exc


def _validated_api_key(api_key: object) -> str:
    if isinstance(api_key, str) and api_key.strip() != "":
        return api_key
    raise ValueError("api_key must be a non-empty string")


def _validated_settings(settings: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if settings is None:
        return None
    if not isinstance(settings, Mapping):
        raise TypeError("settings must be a mapping")
    if any(not isinstance(key, str) for key in settings):
        raise TypeError("settings keys must be strings")
    try:
        encoded = json.dumps(dict(settings), allow_nan=False)
    except TypeError as exc:
        raise TypeError(f"settings must be JSON-serializable: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"settings must be JSON-serializable: {exc}") from exc
    return json.loads(encoded)


def _is_captcha_toggle(name: str) -> bool:
    return name.endswith("_auto_solve") or name.endswith("_auto_open")


def _with_captcha_types_enabled(settings: dict[str, Any]) -> dict[str, Any]:
    updated = dict(settings)
    updated["enabled"] = True
    for name in list(updated):
        if _is_captcha_toggle(name):
            updated[name] = True
    return updated


def _apply_nopecha_settings(
    settings: dict[str, Any],
    api_key: str,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    updated = _with_captcha_types_enabled(settings)
    if overrides:
        updated.update(copy.deepcopy(dict(overrides)))
    updated["key"] = api_key
    return updated


def _nopecha_config_matches(
    settings: dict[str, Any],
    api_key: str,
    overrides: Mapping[str, Any] | None = None,
) -> bool:
    expected = _apply_nopecha_settings(settings, api_key, overrides)
    return json.dumps(settings, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False
    )


def _with_nopecha_config(
    manifest: dict[str, Any],
    api_key: str,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    nopecha_settings = manifest.get("nopecha")
    if not isinstance(nopecha_settings, dict):
        nopecha_settings = {}
    elif _nopecha_config_matches(nopecha_settings, api_key, overrides):
        return None

    updated = dict(manifest)
    updated["nopecha"] = _apply_nopecha_settings(nopecha_settings, api_key, overrides)
    return updated


class _OptionsLike(Protocol):
    def add_argument(self, argument: str, /) -> Any: ...


_OptionsT = TypeVar("_OptionsT", bound=_OptionsLike)

_LOAD_EXTENSION_FLAG = "--load-extension"
_DISABLE_EXTENSIONS_FLAG = "--disable-extensions-except"


def _extension_load_args(extension_dir: str) -> list[str]:
    return [
        f"{_DISABLE_EXTENSIONS_FLAG}={extension_dir}",
        f"{_LOAD_EXTENSION_FLAG}={extension_dir}",
    ]


def _validated_add_argument(options: object) -> Any:
    add_argument = getattr(options, "add_argument", None)
    if not callable(add_argument):
        raise TypeError("options must provide a callable add_argument(argument) method")
    return add_argument


def _comma_paths(value: str) -> list[str]:
    return [path.strip() for path in value.split(",") if path.strip()]


def _merged_extension_paths(arguments: list[Any], extension_dir: str) -> list[str]:
    paths: list[str] = []
    prefixes = (f"{_DISABLE_EXTENSIONS_FLAG}=", f"{_LOAD_EXTENSION_FLAG}=")
    for argument in arguments:
        if not isinstance(argument, str):
            continue
        for prefix in prefixes:
            if argument.startswith(prefix):
                for path in _comma_paths(argument[len(prefix):]):
                    if path not in paths:
                        paths.append(path)
    if extension_dir not in paths:
        paths.append(extension_dir)
    return paths


def _apply_extension_arguments(
    options: _OptionsT, extension_dir: str, add_argument: Any
) -> None:
    arguments = getattr(options, "arguments", None)
    if not isinstance(arguments, list):
        for argument in _extension_load_args(extension_dir):
            add_argument(argument)
        return

    merged = _merged_extension_paths(arguments, extension_dir)
    flags = {
        _DISABLE_EXTENSIONS_FLAG: f"{_DISABLE_EXTENSIONS_FLAG}={','.join(merged)}",
        _LOAD_EXTENSION_FLAG: f"{_LOAD_EXTENSION_FLAG}={','.join(merged)}",
    }
    backing_list = getattr(options, "arguments", None) is arguments
    existing: dict[str, int] = {}
    for index, argument in enumerate(arguments):
        if not isinstance(argument, str):
            continue
        for name in flags:
            if name not in existing and argument.startswith(f"{name}="):
                existing[name] = index
    for name, flag in flags.items():
        if name in existing and backing_list:
            arguments[existing[name]] = flag
        elif name in existing:
            if flag not in arguments:
                add_argument(flag)
        elif backing_list:
            arguments.append(flag)
        else:
            if flag not in arguments:
                add_argument(flag)


def _validated_version_tag(version: str | None) -> str:
    if not isinstance(version, str):
        return ""
    tag = _normalized_version(version)
    if not tag:
        return ""
    if (
        tag in {".", ".."}
        or ".." in tag
        or any(
            char in _VERSION_TAG_FORBIDDEN or char.isspace() for char in tag
        )
    ):
        raise ValueError(f"Invalid version tag: {tag!r}")
    return tag


def _automation_zip_url_for_version(version: str | None) -> str:
    tag = _validated_version_tag(version)
    if tag:
        return _AUTOMATION_ZIP_TAG.format(tag=tag)
    return _AUTOMATION_ZIP_LATEST


def _normalized_realpath(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _is_same_or_ancestor(path: str, other: str) -> bool:
    normalized_path = _normalized_realpath(path)
    normalized_other = _normalized_realpath(other)
    if normalized_path == normalized_other:
        return True
    prefix = normalized_path
    if not prefix.endswith(os.sep):
        prefix += os.sep
    return normalized_other.startswith(prefix)


def _validate_download_destination(absolute: str, force: bool) -> None:
    if os.path.islink(absolute):
        raise ValueError(f"Refusing to download into symlink: {absolute}")
    if os.path.lexists(absolute) and not os.path.isdir(absolute):
        raise ValueError(f"Refusing to overwrite existing file: {absolute}")
    if os.path.dirname(absolute) == absolute:
        raise ValueError(f"Refusing to download into filesystem root: {absolute}")
    if _is_same_or_ancestor(absolute, os.getcwd()):
        raise ValueError(
            f"Refusing to overwrite current working directory or its ancestor: {absolute}"
        )
    home = os.path.expanduser("~")
    if home and home != "~" and _normalized_realpath(absolute) == _normalized_realpath(home):
        raise ValueError(f"Refusing to overwrite home directory: {absolute}")
    if os.path.isdir(absolute) and not force:
        entries = os.listdir(absolute)
        manifest = os.path.join(absolute, _MANIFEST_NAME)
        if entries and not os.path.isfile(manifest):
            raise ValueError(
                f"Refusing to overwrite non-empty directory without {_MANIFEST_NAME}: "
                f"{absolute} (use --force to overwrite)"
            )


def _replace_downloaded_directory(staging: str, dest: str) -> None:
    if not os.path.lexists(dest):
        os.replace(staging, dest)
        return
    backup = tempfile.mkdtemp(prefix=".nopecha-backup-", dir=os.path.dirname(dest))
    os.rmdir(backup)
    os.replace(dest, backup)
    try:
        os.replace(staging, dest)
    except BaseException:
        try:
            os.replace(backup, dest)
        except OSError:
            pass
        raise
    shutil.rmtree(backup, ignore_errors=True)


def download_automation_build(
    dest: str | os.PathLike[str],
    version: str | None = None,
    force: bool = False,
) -> str:
    """Download and extract the Automation Build zip into ``dest``.

    The archive is extracted into a temporary staging directory and replaces
    ``dest`` only after extraction succeeds, so a bad archive leaves an existing
    directory intact. Return the absolute destination path.
    """
    url = _automation_zip_url_for_version(version)
    absolute = os.path.abspath(os.fspath(dest))
    _validate_download_destination(absolute, force)
    payload = _fetch_bytes(url)
    parent = os.path.dirname(absolute)
    os.makedirs(parent, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".nopecha-download-", dir=parent)
    try:
        _extract_zip(payload, staging)
        _replace_downloaded_directory(staging, absolute)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return absolute


def _is_cache_lookup_fallback_error(exc: Exception) -> bool:
    if isinstance(exc, requests.exceptions.HTTPError):
        status = _response_status_code(exc.response)
        return status == 403 or _is_retryable_status_code(status)
    return isinstance(exc, _RETRYABLE_NETWORK_ERRORS)


def _manifest_read_error(exc: Exception) -> str:
    if isinstance(exc, FileNotFoundError):
        return "manifest.json not found"
    if isinstance(exc, json.JSONDecodeError):
        return f"manifest.json is not valid JSON: {exc}"
    if isinstance(exc, TypeError):
        return str(exc)
    return f"Failed to read manifest.json: {exc}"


class Nopecha(Extension):
    """Point an unpacked Automation Build at a NopeCHA API key.

    The key is written to the Nopecha Manifest Config, ``manifest["nopecha"]["key"]``,
    and every captcha ``*_auto_solve`` / ``*_auto_open`` flag is turned on.
    Optional ``settings`` are merged on top of those defaults into
    ``manifest["nopecha"]``; unknown keys are preserved and ``key`` still comes
    from ``api_key``. It is not passed into ``chrome_extension_python``, so
    ``load()`` does not persist it in ``package_storage.json``.

    When no Extension Directory is supplied, ``load()`` downloads
    ``chromium_automation.zip`` into ``extensions/NopeCHA``.

    If ``api_key`` is omitted or ``None``, the key is read from the
    ``NOPECHA_API_KEY`` environment variable.
    """

    def __init__(
        self,
        api_key: str | None = None,
        extension_path: str | os.PathLike[str] | None = None,
        version: str | None = None,
        extension_id: str = "dknlfmjaanfblgfdfebhijalfmhmjjjo",
        extension_name: str = "NopeCHA",
        settings: Mapping[str, Any] | None = None,
    ) -> None:
        key = _validated_api_key(os.environ.get(_API_KEY_ENV_VAR) if api_key is None else api_key)
        self.settings = _validated_settings(settings)
        self._user_supplied_path = False
        self._count_path_as_user_supplied = False
        super().__init__(
            extension_id=extension_id,
            extension_name=extension_name,
        )
        self._count_path_as_user_supplied = True
        self.api_key = key
        self.version = version
        if extension_path is not None:
            self.extension_path = extension_path

    @property
    def extension_path(self) -> str:
        return self._extension_path

    @extension_path.setter
    def extension_path(self, extension_path: str | os.PathLike[str]) -> None:
        path = os.fspath(extension_path)
        self._extension_path = path
        if os.path.isabs(path):
            self.extension_absolute_path = os.path.abspath(path)
        else:
            self.extension_absolute_path = relative_path(path)
        if self._count_path_as_user_supplied:
            self._user_supplied_path = True

    def get_file(self, path: str) -> File:
        relative = path.lstrip("/\\")
        return File(os.path.join(self.extension_absolute_path, relative))

    def _api_key_for_patch(self, api_key: str | None) -> str:
        if api_key is None:
            return _validated_api_key(self.api_key)
        return _validated_api_key(api_key)

    def _read_manifest(self, relative_manifest_path: str) -> dict[str, Any]:
        parsed = json.loads(self.get_file(relative_manifest_path).get_contents())
        if isinstance(parsed, dict):
            return parsed
        raise TypeError("manifest.json must contain a JSON object")

    def _write_manifest(self, manifest: dict[str, Any], relative_manifest_path: str = _MANIFEST_NAME) -> None:
        rendered = json.dumps(manifest, indent=2) + "\n"
        self.get_file(relative_manifest_path).write_contents(rendered)

    def _manifest_for_write(self, api_key: str | None) -> dict[str, Any] | None:
        key = self._api_key_for_patch(api_key)
        return _with_nopecha_config(
            self._read_manifest(_MANIFEST_NAME), key, self.settings
        )

    def _plan_update(self, api_key: str | None) -> tuple[PatchReport, dict[str, Any] | None]:
        report: PatchReport = {"modified": [], "skipped": [], "errors": []}
        try:
            updated = self._manifest_for_write(api_key)
        except _MANIFEST_READ_ERRORS as exc:
            report["errors"].append(_manifest_read_error(exc))
            return report, None

        if updated is None:
            report["skipped"].append(_MANIFEST_NAME)
            return report, None
        return report, updated

    def _apply_update(
        self, api_key: str | None
    ) -> tuple[PatchReport, dict[str, Any] | None]:
        report, updated = self._plan_update(api_key)
        if updated is None:
            return report, None
        try:
            self._write_manifest(updated)
        except OSError as exc:
            report["errors"].append(f"Failed to write manifest.json: {exc}")
            return report, None
        report["modified"].append(_MANIFEST_NAME)
        return report, updated

    def update_files(self, api_key: str | None = None) -> PatchReport:
        """Write the API key, enable captcha types, and apply ``settings``.

        ``settings`` is applied on top of the default auto-enable toggles.
        A manifest that already matches the desired configuration leaves the
        file untouched. ``manifest.json`` is listed in ``modified`` only after
        a successful write.
        """
        report, _ = self._apply_update(api_key)
        return report

    def quick_patch_file(self, path: str = _MANIFEST_NAME, api_key: str | None = None) -> bool:
        """Patch one ``manifest.json``. Return False when the path or file cannot be patched."""
        relative_manifest_path = path.lstrip("/\\")
        if os.path.basename(relative_manifest_path) != _MANIFEST_NAME:
            return False
        key = self._api_key_for_patch(api_key)
        try:
            updated = _with_nopecha_config(
                self._read_manifest(relative_manifest_path), key, self.settings
            )
            if updated is not None:
                self._write_manifest(updated, relative_manifest_path)
        except _MANIFEST_READ_ERRORS:
            return False
        return True

    def _cached_version_name(self) -> str | None:
        try:
            manifest = self._read_manifest(_MANIFEST_NAME)
        except _MANIFEST_READ_ERRORS:
            return None
        name = manifest.get("version_name")
        if isinstance(name, str) and name.strip() != "":
            return name.strip()
        return None

    def _pinned_release_tag(self) -> str | None:
        if not isinstance(self.version, str):
            return None
        tag = _normalized_version(self.version)
        return tag or None

    def _desired_tag(self) -> str:
        tag = self._pinned_release_tag()
        if tag is not None:
            return tag
        return _latest_release_tag()

    def _cache_is_stale(self) -> bool:
        cached = self._cached_version_name()
        if cached is None:
            return True
        try:
            desired = self._desired_tag()
        except requests.exceptions.RequestException as exc:
            if self.force_update or not _is_cache_lookup_fallback_error(exc):
                raise
            return False
        return _normalized_version(cached) != _normalized_version(desired)

    def _has_cached_manifest(self) -> bool:
        try:
            self._read_manifest(_MANIFEST_NAME)
        except _MANIFEST_READ_ERRORS:
            return False
        return True

    def _automation_zip_url(self) -> str:
        return _automation_zip_url_for_version(self.version)

    def download(self) -> None:
        """Fetch the Automation Build zip into the Extension Directory cache."""
        if self._user_supplied_path:
            return
        download_automation_build(
            self.extension_absolute_path, self.version, force=True
        )

    def load(self, with_command_line_option: bool = True) -> str:
        """Patch ``manifest.json`` and return the Chrome load flag.

        When no Extension Directory was supplied, fetches the Automation Build
        first. Raises ``FileNotFoundError`` when the manifest is missing. Read
        and write failures propagate (``ValueError``, ``TypeError``, or
        ``OSError``) instead of returning a path for an unpatched manifest.
        """
        manifest_path = os.path.join(self.extension_absolute_path, _MANIFEST_NAME)
        if not self._user_supplied_path and (
            not os.path.isfile(manifest_path)
            or self.force_update
            or self._cache_is_stale()
        ):
            try:
                self.download()
            except requests.exceptions.RequestException as exc:
                if (
                    self.force_update
                    or not _is_cache_lookup_fallback_error(exc)
                    or not self._has_cached_manifest()
                ):
                    raise
            manifest_path = os.path.join(self.extension_absolute_path, _MANIFEST_NAME)
        if not os.path.isfile(manifest_path):
            raise FileNotFoundError(manifest_path)
        updated = self._manifest_for_write(self.api_key)
        if updated is not None:
            self._write_manifest(updated)
        if with_command_line_option:
            return f"--load-extension={self.extension_absolute_path}"
        return self.extension_absolute_path

    def playwright_args(self) -> list[str]:
        """Return Playwright Chromium args that load the patched Extension Directory."""
        extension_dir = self.load(with_command_line_option=False)
        return _extension_load_args(extension_dir)

    def selenium_options(self, options: _OptionsT) -> _OptionsT:
        """Add Selenium Chrome options that load the patched Extension Directory."""
        add_argument = _validated_add_argument(options)
        extension_dir = self.load(with_command_line_option=False)
        _apply_extension_arguments(options, extension_dir, add_argument)
        return options


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Write an API key into the NopeCHA Automation Build manifest.json."
    )
    parser.add_argument(
        "extension_dir",
        help="Path to the unpacked Automation Build directory",
    )
    parser.add_argument(
        "--key-env",
        default=_API_KEY_ENV_VAR,
        help=f"Environment variable holding the API key (default: {_API_KEY_ENV_VAR})",
    )
    parser.add_argument(
        "--key-stdin",
        action="store_true",
        help="Read the API key from stdin",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write manifest.json. Omit this flag for a dry run",
    )
    return parser


def _cli_api_key(read_stdin: bool, env_name: str) -> str:
    if read_stdin:
        api_key = sys.stdin.read()
        if api_key.endswith("\r\n"):
            api_key = api_key[:-2]
        elif api_key.endswith("\n"):
            api_key = api_key[:-1]
        return api_key
    try:
        return os.environ[env_name]
    except KeyError as exc:
        raise ValueError(f"Environment variable {env_name} is not set") from exc


def _run_cli(read_stdin: bool, env_name: str, extension_dir: str, write: bool) -> PatchReport:
    api_key = _validated_api_key(_cli_api_key(read_stdin, env_name))
    extension = Nopecha(api_key=api_key, extension_path=extension_dir)
    if write:
        return extension.update_files()
    report, updated_manifest = extension._plan_update(None)
    if updated_manifest is not None:
        report["modified"].append(_MANIFEST_NAME)
    return report


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        report = _run_cli(args.key_stdin, args.key_env, args.extension_dir, args.write)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
