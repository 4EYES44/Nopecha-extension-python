# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- HTTP retry with exponential backoff for transient network errors (`Timeout`, `ConnectionError`, `ChunkedEncodingError`) and HTTP `429`/`5xx` responses during Automation Build downloads, honoring numeric `Retry-After` headers on `429`.
- `GITHUB_TOKEN` / `GH_TOKEN` bearer auth for `api.github.com` requests and a `User-Agent` header on all download requests.
- Cached-build fallback when the latest-release staleness check or download is rate-limited or fails transiently, including when the cached manifest has no `version_name`.
- `--diff` flag for `nopecha-extension patch` (with and without `--dry-run`) that reports sorted `manifest["nopecha"]` changes (`before`/`after`) with the `key` and `keys` fields redacted.

### Fixed
- `load()` no longer crashes when GitHub's latest-release API is rate-limited and a valid cached Automation Build already exists.

## 0.0.3 - 2026-12-30

### Added
- `nopecha-extension` CLI with `download` and `patch` subcommands.
- `NopechaSettings` for writing the full NOPEcha settings section of `manifest.json`; the CLI merges settings files with `--settings`.
- `selenium_options()` and `playwright_args()` helpers for launching Chrome with the extension loaded.
- MIT License (`LICENSE`).
- `CONTRIBUTING.md` with `uv` setup, test, and build instructions.
- GitHub issue templates for bug reports and feature requests, and a pull request template.
- Runnable Botasaurus, Selenium, and Playwright examples under `examples/`.
- `Nopecha.__init__` accepts `extension_path` and `version`. `load()` downloads `chromium_automation.zip` from NOPEcha GitHub releases when no Extension Directory is supplied, and re-downloads when the cached `version_name` differs from the latest release.
- Pinned Automation Build downloads via `version="0.6.1"` (leading `v`/`V` is normalized).
- Unit tests and GitHub Actions CI (tests on Python 3.8, 3.11, 3.12, 3.13 and a wheel build check).

### Changed
- README: added requirements, Automation Build unzip steps, Selenium and Playwright examples, troubleshooting, and Terms of Use.
- The patcher writes the API key to `manifest["nopecha"]["key"]`, enables `enabled` and every `*_auto_solve` / `*_auto_open` flag, and preserves delay times, selectors, and the top-level Chrome extension `"key"`.
- Only `manifest.json` is written; JavaScript and HTML files are no longer rewritten.
- The `python -m nopecha_extension.patcher` CLI is a dry run by default, writes only with `--write`, and reads the key from the environment (`--key-env`, default `NOPECHA_API_KEY`) or stdin (`--key-stdin`) instead of a positional argument.
- API keys that are empty, whitespace-only, `None`, or non-string raise `ValueError("api_key must be a non-empty string")` before any write.
- `update_files()` is idempotent: unchanged manifests are reported under `skipped` and not rewritten, and write failures are reported under `errors`.
- `load()` raises `FileNotFoundError` for a missing `manifest.json` and no longer persists the API key in `chrome_extension_python`'s `package_storage.json`.
- Requires Python 3.8+ (raised from 3.7) and adds `requests>=2.20.0` as a dependency.

### Fixed
- The API key is now written to the Automation Build's `manifest["nopecha"]["key"]`; previous releases only patched regex placeholders and never set that field.
- Assigning `ext.extension_path` now updates the Extension Directory used by `update_files()` and `load()` (#3).

## 0.0.2 - 2025-12-12

### Changed
- Updated PyPI metadata and README: new project summary, author email, Markdown long description, and `chrome_extension_python>=1.0.0` dependency.
- No code changes from 0.0.1.

## 0.0.1 - 2025-12-12

### Added
- Initial PyPI release of `nopecha-extension`.
- `Nopecha(Extension)` class to patch an unpacked NOPEcha Automation Build with an API key.
- `update_files()` report (`modified`, `skipped`, `errors`) and `quick_patch_file()`.
- Regex replacement of API key placeholders (such as `apiKey: ''`, `api_key`, and `NOPECHA_API_KEY`) in JavaScript, HTML, and `manifest.json`.
