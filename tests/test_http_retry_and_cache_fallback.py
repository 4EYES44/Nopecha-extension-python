from __future__ import annotations

import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import requests

import nopecha_extension.patcher as patcher
from nopecha_extension.patcher import Nopecha

MARKER = "automation-build-marker.txt"
AUTOMATION_MANIFEST = {
    "nopecha": {
        "key": "",
        "keys": [],
        "enabled": True,
        "hcaptcha_auto_solve": True,
        "hcaptcha_auto_open": False,
        "recaptcha_auto_solve": False,
        "recaptcha_auto_open": False,
        "turnstile_auto_solve": True,
    },
    "name": "NOPEcha: CAPTCHA Solver",
    "version": "0.6.1",
    "version_name": "v0.6.1",
    "manifest_version": 3,
    "key": "extension-public-key",
}


@contextmanager
def _in_temp_cwd():
    with tempfile.TemporaryDirectory() as tmp:
        previous = os.getcwd()
        os.chdir(tmp)
        try:
            yield tmp
        finally:
            os.chdir(previous)


def _automation_zip() -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("manifest.json", json.dumps(AUTOMATION_MANIFEST))
        archive.writestr(MARKER, "from-github-automation-zip")
    return buf.getvalue()


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload=None,
        content: bytes = b"ok",
        headers=None,
    ):
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self.headers = {} if headers is None else headers

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(
                f"HTTP {self.status_code}", response=self
            )

    def json(self):
        return self._payload


class HttpRetryTest(unittest.TestCase):
    def _fetch_bytes_with(self, sequence):
        calls = []

        def fake_http_get(url: str, **kwargs):
            calls.append((url, kwargs))
            item = sequence.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        with patch.object(patcher, "http_get", fake_http_get), patch.object(
            patcher.time, "sleep"
        ) as sleep:
            try:
                result = patcher._fetch_bytes("https://example.com/archive.zip")
            except Exception as exc:
                return calls, sleep, None, exc
        return calls, sleep, result, None

    def test_retries_timeout_and_connection_errors_then_succeeds(self):
        for error in (
            requests.exceptions.Timeout("timed out"),
            requests.exceptions.ConnectionError("connection dropped"),
            requests.exceptions.ChunkedEncodingError("truncated chunk"),
        ):
            with self.subTest(error=type(error).__name__):
                calls, sleep, result, exc = self._fetch_bytes_with(
                    [error, FakeResponse(200, content=b"payload")]
                )
                self.assertIsNone(exc)
                self.assertEqual(result, b"payload")
                self.assertEqual(len(calls), 2)
                self.assertEqual(sleep.call_count, 1)

    def test_retries_429_and_5xx_status_codes_then_succeeds(self):
        for status in (429, 500, 503):
            with self.subTest(status=status):
                calls, sleep, result, exc = self._fetch_bytes_with(
                    [FakeResponse(status), FakeResponse(200, content=b"payload")]
                )
                self.assertIsNone(exc)
                self.assertEqual(result, b"payload")
                self.assertEqual(len(calls), 2)
                self.assertEqual(sleep.call_count, 1)

    def test_exhausts_three_attempts_with_backoff(self):
        calls, sleep, result, exc = self._fetch_bytes_with(
            [FakeResponse(503), FakeResponse(503), FakeResponse(503)]
        )
        self.assertIsNone(result)
        self.assertIsInstance(exc, requests.exceptions.HTTPError)
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.call_count, 2)

    def test_exhausts_three_attempts_for_network_errors(self):
        calls, sleep, result, exc = self._fetch_bytes_with(
            [
                requests.exceptions.ConnectionError("down"),
                requests.exceptions.Timeout("slow"),
                requests.exceptions.ConnectionError("down"),
            ]
        )
        self.assertIsNone(result)
        self.assertIsInstance(exc, requests.exceptions.ConnectionError)
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.call_count, 2)

    def test_does_not_retry_non_retryable_4xx(self):
        for status in (400, 404):
            with self.subTest(status=status):
                calls, sleep, result, exc = self._fetch_bytes_with(
                    [FakeResponse(status), FakeResponse(200, content=b"never")]
                )
                self.assertIsNone(result)
                self.assertIsInstance(exc, requests.exceptions.HTTPError)
                self.assertEqual(len(calls), 1)
                self.assertEqual(sleep.call_count, 0)

    def test_honours_numeric_retry_after_with_cap_on_429(self):
        cases = (
            ("Retry-After", "3", 3.0),
            ("Retry-After", "120", 60.0),
            ("retry-after", "0", 0.0),
            ("Retry-After", "not-a-number", 0.2),
            ("Retry-After", "-5", 0.2),
            ("Retry-After", "nan", 0.2),
            ("Retry-After", "inf", 0.2),
        )
        for header_name, header_value, expected_delay in cases:
            with self.subTest(header=header_name, value=header_value):
                responses = [
                    FakeResponse(429, headers={header_name: header_value}),
                    FakeResponse(200, content=b"payload"),
                ]
                with patch.object(
                    patcher, "http_get", side_effect=lambda url, **kwargs: responses.pop(0)
                ), patch.object(patcher.time, "sleep") as sleep:
                    result = patcher._fetch_bytes("https://example.com/archive.zip")
                self.assertEqual(result, b"payload")
                sleep.assert_called_once_with(expected_delay)

    def test_retry_after_only_honoured_for_429(self):
        responses = [
            FakeResponse(503, headers={"Retry-After": "5"}),
            FakeResponse(200, content=b"payload"),
        ]
        with patch.object(
            patcher, "http_get", side_effect=lambda url, **kwargs: responses.pop(0)
        ), patch.object(patcher.time, "sleep") as sleep:
            result = patcher._fetch_bytes("https://example.com/archive.zip")
        self.assertEqual(result, b"payload")
        sleep.assert_called_once_with(patcher._RETRY_BACKOFF_SECONDS)

    def test_fetch_json_retries_and_returns_payload(self):
        responses = [
            FakeResponse(502),
            FakeResponse(200, payload={"tag_name": "0.6.1"}),
        ]
        with patch.object(
            patcher, "http_get", side_effect=lambda url, **kwargs: responses.pop(0)
        ), patch.object(patcher.time, "sleep"):
            payload = patcher._fetch_json(
                "https://api.github.com/repos/NopeCHALLC/nopecha-extension/releases/latest"
            )
        self.assertEqual(payload, {"tag_name": "0.6.1"})

    def test_headers_include_user_agent_and_token_only_for_api_github_com(self):
        api_url = "https://api.github.com/repos/NopeCHALLC/nopecha-extension/releases/latest"
        other_url = "https://github.com/NopeCHALLC/nopecha-extension/releases/latest/download/chromium_automation.zip"
        cases = (
            ("GitHub token", {"GITHUB_TOKEN": "github-token"}, "Bearer github-token"),
            ("GH token fallback", {"GH_TOKEN": "gh-token"}, "Bearer gh-token"),
            (
                "GitHub token wins over GH token",
                {"GITHUB_TOKEN": "github-token", "GH_TOKEN": "gh-token"},
                "Bearer github-token",
            ),
            (
                "empty GitHub token falls back to GH token",
                {"GITHUB_TOKEN": "  ", "GH_TOKEN": "gh-token"},
                "Bearer gh-token",
            ),
        )
        for name, env_updates, expected_auth in cases:
            with self.subTest(name):
                captured = {}

                def fake_http_get(url: str, **kwargs):
                    captured["url"] = url
                    captured["headers"] = kwargs["headers"]
                    return FakeResponse(200, payload={"ok": True})

                clean_env = {
                    key: value
                    for key, value in os.environ.items()
                    if key not in ("GITHUB_TOKEN", "GH_TOKEN")
                }
                clean_env.update(env_updates)
                with patch.dict(os.environ, clean_env, clear=True), patch.object(
                    patcher, "http_get", fake_http_get
                ):
                    patcher._fetch_json(api_url)
                headers = captured["headers"]
                self.assertTrue(headers.get("User-Agent"))
                self.assertEqual(headers.get("Authorization"), expected_auth)

        for url, env_updates in (
            (api_url, {}),
            (other_url, {"GITHUB_TOKEN": "github-token", "GH_TOKEN": "gh-token"}),
        ):
            with self.subTest(url=url, env=env_updates):
                captured = {}

                def fake_http_get(url: str, **kwargs):
                    captured["headers"] = kwargs["headers"]
                    return FakeResponse(200, content=b"payload")

                clean_env = {
                    key: value
                    for key, value in os.environ.items()
                    if key not in ("GITHUB_TOKEN", "GH_TOKEN")
                }
                clean_env.update(env_updates)
                with patch.dict(os.environ, clean_env, clear=True), patch.object(
                    patcher, "http_get", fake_http_get
                ):
                    patcher._fetch_bytes(url)
                headers = captured["headers"]
                self.assertTrue(headers.get("User-Agent"))
                self.assertNotIn("Authorization", headers)


class CacheFallbackTest(unittest.TestCase):
    def _prepare_cache(self) -> Path:
        zip_bytes = _automation_zip()
        with patch.object(patcher, "_fetch_bytes", lambda url: zip_bytes), patch.object(
            patcher, "_fetch_json", lambda url: {"tag_name": "0.6.1"}
        ):
            ext = Nopecha(api_key="initial-key")
            return Path(ext.load(with_command_line_option=False))

    def _remove_version_name(self, cache: Path) -> None:
        manifest_path = cache / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.pop("version_name", None)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def test_load_reuses_cached_build_on_rate_limit_and_transient_errors(self):
        errors = (
            requests.exceptions.HTTPError(
                "403 Client Error: rate limit", response=FakeResponse(403)
            ),
            requests.exceptions.HTTPError(
                "429 Too Many Requests", response=FakeResponse(429)
            ),
            requests.exceptions.HTTPError(
                "503 Service Unavailable", response=FakeResponse(503)
            ),
            requests.exceptions.ConnectionError("network down"),
            requests.exceptions.Timeout("slow"),
            requests.exceptions.ChunkedEncodingError("truncated chunk"),
        )
        for error in errors:
            with self.subTest(error=repr(error)):
                with _in_temp_cwd():
                    cache = self._prepare_cache()

                    def fail_download(url: str) -> bytes:
                        raise AssertionError("cached build must be reused")

                    with patch.object(
                        patcher, "_fetch_json", side_effect=error
                    ), patch.object(patcher, "_fetch_bytes", fail_download):
                        ext = Nopecha(api_key="updated-key")
                        loaded = ext.load(with_command_line_option=False)
                    written = json.loads(
                        (cache / "manifest.json").read_text(encoding="utf-8")
                    )
                    self.assertEqual(loaded, str(cache))
                    self.assertEqual(written["nopecha"]["key"], "updated-key")

    def test_load_reuses_cached_manifest_without_version_name_on_download_failure(self):
        errors = (
            requests.exceptions.ConnectionError("network down"),
            requests.exceptions.Timeout("slow"),
            requests.exceptions.ChunkedEncodingError("truncated chunk"),
            requests.exceptions.HTTPError(
                "429 Too Many Requests", response=FakeResponse(429)
            ),
            requests.exceptions.HTTPError(
                "403 Forbidden", response=FakeResponse(403)
            ),
        )
        for error in errors:
            with self.subTest(error=repr(error)):
                with _in_temp_cwd():
                    cache = self._prepare_cache()
                    self._remove_version_name(cache)
                    with patch.object(
                        patcher,
                        "_fetch_json",
                        side_effect=AssertionError("latest API must not be called"),
                    ), patch.object(patcher, "_fetch_bytes", side_effect=error):
                        ext = Nopecha(api_key="updated-key")
                        loaded = ext.load(with_command_line_option=False)
                    written = json.loads(
                        (cache / "manifest.json").read_text(encoding="utf-8")
                    )
                    self.assertEqual(loaded, str(cache))
                    self.assertNotIn("version_name", written)
                    self.assertEqual(written["nopecha"]["key"], "updated-key")

    def test_load_reuses_cached_build_when_stale_download_fails_transiently(self):
        with _in_temp_cwd():
            cache = self._prepare_cache()
            with patch.object(
                patcher, "_fetch_json", return_value={"tag_name": "0.6.2"}
            ), patch.object(
                patcher,
                "_fetch_bytes",
                side_effect=requests.exceptions.ChunkedEncodingError("truncated"),
            ):
                ext = Nopecha(api_key="updated-key")
                loaded = ext.load(with_command_line_option=False)
            written = json.loads(
                (cache / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(loaded, str(cache))
            self.assertEqual(written["nopecha"]["key"], "updated-key")

    def test_load_raises_without_cache_when_download_fails(self):
        with _in_temp_cwd():
            with patch.object(
                patcher,
                "_fetch_bytes",
                side_effect=requests.exceptions.ConnectionError("network down"),
            ):
                ext = Nopecha(api_key="key")
                with self.assertRaises(requests.exceptions.ConnectionError):
                    ext.load(with_command_line_option=False)

    def test_load_raises_with_invalid_cached_manifest_when_download_fails(self):
        with _in_temp_cwd():
            cache = self._prepare_cache()
            (cache / "manifest.json").write_text("{not json", encoding="utf-8")
            with patch.object(
                patcher,
                "_fetch_bytes",
                side_effect=requests.exceptions.ConnectionError("network down"),
            ):
                ext = Nopecha(api_key="key")
                with self.assertRaises(requests.exceptions.ConnectionError):
                    ext.load(with_command_line_option=False)

    def test_load_raises_with_force_update_even_with_cache(self):
        for remove_version_name in (False, True):
            with self.subTest(remove_version_name=remove_version_name):
                with _in_temp_cwd():
                    cache = self._prepare_cache()
                    if remove_version_name:
                        self._remove_version_name(cache)
                    with patch.object(
                        patcher,
                        "_fetch_bytes",
                        side_effect=requests.exceptions.ConnectionError("network down"),
                    ), patch.object(patcher, "_fetch_json", side_effect=AssertionError):
                        ext = Nopecha(api_key="key")
                        ext.force_update = True
                        with self.assertRaises(requests.exceptions.ConnectionError):
                            ext.load(with_command_line_option=False)

    def test_load_does_not_fallback_on_non_fallback_download_error(self):
        with _in_temp_cwd():
            cache = self._prepare_cache()
            self._remove_version_name(cache)
            error = requests.exceptions.HTTPError(
                "404 Client Error", response=FakeResponse(404)
            )
            with patch.object(patcher, "_fetch_bytes", side_effect=error):
                ext = Nopecha(api_key="key")
                with self.assertRaises(requests.exceptions.HTTPError):
                    ext.load(with_command_line_option=False)

    def test_cache_staleness_check_propagates_non_fallback_errors(self):
        errors = (
            requests.exceptions.HTTPError(
                "404 Client Error", response=FakeResponse(404)
            ),
            requests.exceptions.HTTPError("rate limit without response"),
            requests.exceptions.InvalidURL("bad url"),
            requests.exceptions.MissingSchema("api.github.com"),
            requests.exceptions.RequestException("generic failure"),
        )
        for error in errors:
            with self.subTest(error=repr(error)):
                with _in_temp_cwd():
                    self._prepare_cache()
                    ext = Nopecha(api_key="key")
                    with patch.object(patcher, "_fetch_json", side_effect=error):
                        with self.assertRaises(type(error)):
                            ext._cache_is_stale()


if __name__ == "__main__":
    unittest.main()
