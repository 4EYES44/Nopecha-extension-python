# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- MIT License (`LICENSE`).
- `CONTRIBUTING.md` with `uv` setup, test, and build instructions.
- GitHub issue templates for bug reports and feature requests, and a pull request template.
- Runnable Botasaurus, Selenium, and Playwright examples under `examples/`.

### Changed
- README: added requirements, Automation Build unzip steps, Selenium and Playwright examples, troubleshooting, and Terms of Use.

## [0.0.3] - 2026-10-17

Version in `pyproject.toml`; not yet published to PyPI.

### Added
- `Nopecha.__init__` accepts `extension_path` and `version`. `load()` downloads `chromium_automation.zip` from NOPEcha GitHub releases when no Extension Directory is supplied, and re-downloads when the cached `version_name` differs from the latest release.
- Pinned Automation Build downloads via `version="0.6.1"` (leading `v`/`V` is normalized).
- `python -m nopecha_extension.patcher` CLI: dry run by default, `--write`, `--key-env`, and `--key-stdin`.
- Unit tests and GitHub Actions CI (tests on Python 3.8, 3.11, 3.12, 3.13 and a wheel build check).
- `load(with_command_line_option=False)` to return the Extension Directory path instead of the Chrome flag.

### Changed
- The patcher writes the API key to `manifest["nopecha"]["key"]`, enables `enabled` and every `*_auto_solve` / `*_auto_open` flag, and preserves delay times, selectors, and the top-level Chrome extension `"key"`.
- Only `manifest.json` is written; JavaScript and HTML files are no longer rewritten.
- API keys that are empty, whitespace-only, `None`, or non-string raise `ValueError("api_key must be a non-empty string")` before any write.
- `update_files()` is idempotent: unchanged manifests are reported under `skipped` and not rewritten, and write failures are reported under `errors`.
- `load()` returns `--load-extension=<dir>` by default, raises `FileNotFoundError` for a missing `manifest.json`, and no longer persists the API key in `chrome_extension_python`'s `package_storage.json`.
- Requires Python 3.8+ and depends on `chrome_extension_python>=1.0.0` and `requests>=2.20.0`.

### Fixed
- The API key is now written to the Automation Build's `manifest["nopecha"]["key"]`; previous releases only patched regex placeholders and never set that field.
- Pinned `v`-prefixed versions fetch the matching GitHub release URL instead of a 404.

## [0.0.2] - 2025-12-12

### Changed
- Updated PyPI metadata and README: new project summary, author email, Markdown long description, and `chrome_extension_python>=1.0.0` dependency.
- No code changes from 0.0.1.

## [0.0.1] - 2025-12-12

### Added
- Initial PyPI release of `nopecha-extension`.
- `Nopecha(Extension)` class to patch an unpacked NOPEcha Automation Build with an API key.
- `update_files()` report (`modified`, `skipped`, `errors`) and `quick_patch_file()`.
- Regex replacement of API key placeholders (such as `apiKey: ''`, `api_key`, and `NOPECHA_API_KEY`) in JavaScript, HTML, and `manifest.json`.
