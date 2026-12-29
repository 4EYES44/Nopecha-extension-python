# Nopecha Extension Python

[![PyPI version](https://img.shields.io/pypi/v/nopecha-extension.svg)](https://pypi.org/project/nopecha-extension/)
[![test-and-build](https://github.com/4EYES44/Nopecha-extension-python/actions/workflows/main.yml/badge.svg)](https://github.com/4EYES44/Nopecha-extension-python/actions/workflows/main.yml)

Write a NopeCHA API key into an unpacked [Automation Build](https://developers.nopecha.com/guides/extension_advanced/#automation-build) (`chromium_automation.zip`).

The Automation Build reads its key from the Nopecha Manifest Config, `manifest["nopecha"]["key"]` in `manifest.json`. This package sets that field, turns on every captcha `*_auto_solve` and `*_auto_open` flag, and sets `enabled` to `true`. It leaves the rest of the Nopecha Manifest Config alone, including delay times and selectors, and it never rewrites the top-level `"key"` (the Chrome extension public key). It does not modify JavaScript or HTML, and it does not download the Web Store CRX.

Pass `settings` to override or extend the defaults in `manifest["nopecha"]`. `settings` is applied last, so you can disable a solver or the extension itself, set `disabled_hosts`, or write keys this package does not know about. Omitted `settings` keys keep their current value in the manifest, apart from `enabled` and captcha flags, which default to `true`; use separate `extension_path` directories for separate configs on the default shared `extensions/NopeCHA` cache. `manifest["nopecha"]["key"]` still comes from `api_key`.

```python
import os

from nopecha_extension import Nopecha

ext = Nopecha(
    api_key=os.environ["NOPECHA_API_KEY"],
    settings={"hcaptcha_auto_solve": True, "disabled_hosts": ["example.com"]},
)
```

If you omit `extension_path`, `load()` downloads `chromium_automation.zip` from NopeCHA GitHub releases into `extensions/NopeCHA` and re-downloads when `manifest["version_name"]` differs from the latest release tag. Pass `version="0.6.1"` to pin a tag. A user-supplied Extension Directory is never overwritten by a download.

The API key stays in the process. `load()` does not call `chrome_extension_python`'s storage writer, so the key is not saved in `site-packages/chrome_extension_python/package_storage.json`.

## Requirements

- Python 3.8 or newer.
- One browser driver, installed separately, depending on how you launch Chrome: [Botasaurus](https://github.com/omkarcloud/botasaurus) (`pip install botasaurus`), [Selenium](https://www.selenium.dev/) (`pip install selenium`), or [Playwright](https://playwright.dev/python/) (`pip install playwright && playwright install chromium`).

The package is published on [PyPI](https://pypi.org/project/nopecha-extension/):

```bash
pip install nopecha-extension
```

## Patch the Extension Directory

`extension_path` is the unpacked Automation Build directory — the folder that directly contains `manifest.json`. To get one, download `chromium_automation.zip` from [NopeCHA GitHub releases](https://github.com/NopeCHALLC/nopecha-extension/releases) and unzip it:

```bash
curl -LO https://github.com/NopeCHALLC/nopecha-extension/releases/latest/download/chromium_automation.zip
unzip chromium_automation.zip -d path/to/chromium_automation
```

`update_files()` rewrites `manifest.json` when the manifest's Nopecha Manifest Config differs from defaults plus `settings` — the API key, `enabled`, every captcha flag, and every `settings` key. A second call with the same result leaves the file unchanged and reports it under `skipped`.

```python
from nopecha_extension import Nopecha

ext = Nopecha(extension_path="path/to/chromium_automation")
report = ext.update_files()
print(report)
```

`api_key` is optional and defaults to the `NOPECHA_API_KEY` environment variable. Pass `api_key=...` to override the environment variable. If neither is a non-empty string, `Nopecha` raises `ValueError` (`api_key must be a non-empty string`).

A changed key produces:

```json
{
  "modified": [
    "manifest.json"
  ],
  "skipped": [],
  "errors": []
}
```

If `api_key` is omitted or `api_key=None`, it falls back to the `NOPECHA_API_KEY` environment variable. An explicit empty string, a whitespace-only string, or any other non-string value raises `ValueError` (`api_key must be a non-empty string`) before the file is opened for writing, even when `NOPECHA_API_KEY` is set. A `settings` value that is not a mapping, has non-string top-level keys, or contains values that are not JSON-serializable (including `NaN`/`Infinity` and circular references) raises `TypeError` or `ValueError`; the mapping is copied, so later changes to the caller's dict do not affect the instance.

## Load it in Botasaurus

Passing the `Nopecha` instance in `extensions` makes Botasaurus call `load()`, which downloads the Automation Build if needed, patches `manifest.json`, and returns Chrome's `--load-extension` flag. `load()` raises `FileNotFoundError` when a user-supplied Extension Directory has no `manifest.json`.

```python
from botasaurus.browser import Driver, browser

from nopecha_extension import Nopecha

ext = Nopecha()

@browser(extensions=[ext])
def open_example(driver: Driver, data):
    driver.get("https://example.com/")
    driver.prompt()

if __name__ == "__main__":
    open_example()
```

Point `extension_path` at an unpacked Automation Build to skip the download. `load(with_command_line_option=False)` returns the Extension Directory path instead of the flag.

## Load it in Selenium

`selenium_options(options)` downloads and patches the Automation Build if needed, adds `--disable-extensions-except` and `--load-extension` pointing at the Extension Directory, and returns `options`. `selenium` does not need to be installed for this call; only for the surrounding driver code.

```python
from selenium import webdriver

from nopecha_extension import Nopecha

ext = Nopecha()

options = webdriver.ChromeOptions()
ext.selenium_options(options)

driver = webdriver.Chrome(options=options)
driver.get("https://example.com/")
```

## Load it in Playwright

Chromium loads extensions only in a persistent context launched in headful mode. `playwright_args()` downloads and patches the Automation Build if needed and returns the two extension flags for `launch_persistent_context`. `playwright` does not need to be installed for this call; only for the surrounding browser code.

```python
from playwright.sync_api import sync_playwright

from nopecha_extension import Nopecha

ext = Nopecha()

with sync_playwright() as p:
    context = p.chromium.launch_persistent_context(
        "",
        channel="chromium",
        headless=False,
        args=ext.playwright_args(),
    )
    page = context.new_page()
    page.goto("https://example.com/")
```

## Command line

Installing the package adds a `nopecha-extension` command. The API key is read from the environment or stdin, never from a positional argument or option.

Download and extract the Automation Build without needing an API key:

```bash
nopecha-extension download
nopecha-extension download --out path/to/chromium_automation --version 0.6.1
```

`download` writes to `extensions/NopeCHA` by default, or to `--out DIR`. It extracts the zip into a temporary staging directory next to the destination and replaces the destination only after extraction succeeds, so a corrupt or unsafe archive leaves an existing directory intact. The destination must not be a symlink, an existing regular file, a filesystem root, the current working directory or one of its ancestors, or `$HOME`. `--out DIR` may be a new or empty directory or an existing unpacked extension directory containing `manifest.json`; pass `--force` to overwrite a different non-empty directory. `--version TAG` pins a GitHub release tag; omit it for the latest release. The normalized tag must be a single path segment without `/`, `\`, `?`, `#`, `..`, or whitespace.

Patch `manifest.json` in an unpacked Automation Build:

```bash
export NOPECHA_API_KEY="YOUR_NOPECHA_KEY"

nopecha-extension patch path/to/chromium_automation

nopecha-extension patch path/to/chromium_automation --dry-run

nopecha-extension patch path/to/chromium_automation --key-env NOPECHA_API_KEY

printf '%s\n' "$NOPECHA_API_KEY" | nopecha-extension patch path/to/chromium_automation --key-stdin

nopecha-extension patch path/to/chromium_automation --settings settings.json
```

`patch` writes `manifest.json` unless `--dry-run` is passed, which only reports what would change. `--settings settings.json` merges a JSON object into `manifest["nopecha"]` before writing; the API key from `--key-env` or `--key-stdin` is always applied last, so the settings file cannot replace it. Settings values are validated as JSON-serializable, and `--key-env` / `--key-stdin` are mutually exclusive. For example:

```json
{
  "disabled_hosts": ["example.com"],
  "hcaptcha_solve_delay_time": 3000
}
```

`--key-env` defaults to `NOPECHA_API_KEY` and cannot be combined with `--key-stdin`. A missing environment variable or empty key prints an error to stderr and exits with status 2 without modifying the manifest. Invalid settings JSON (including the non-standard `NaN` and `Infinity` constants), an unreadable settings file, or a settings file that is not a JSON object also exits with status 2. Manifest read or write errors exit with status 1.

The legacy module interface is still available and defaults to a dry run unless `--write` is passed:

```bash
python -m nopecha_extension.patcher path/to/chromium_automation --write
```

## Troubleshooting

- `ValueError: api_key must be a non-empty string` — either an explicit `api_key` is blank or not a string (even when `NOPECHA_API_KEY` is set), or `api_key` was omitted/`None` and `NOPECHA_API_KEY` is unset or blank. Export a real key (`export NOPECHA_API_KEY="..."`) before constructing `Nopecha` or pass a real `api_key=...`.
- `FileNotFoundError` from `load()` — the Extension Directory you supplied has no `manifest.json`. Point `extension_path` at the folder that directly contains `manifest.json`; unzipping sometimes creates a nested folder.
- The extension does not load in headless Chrome — Chromium's old headless mode ignores extensions. Run headful (drop `--headless` in Selenium, use `headless=False` in Playwright).
- The Automation Build download fails — `load()` without `extension_path` fetches the zip from GitHub releases, which requires network access to `github.com`. Download `chromium_automation.zip` manually, unzip it as shown above, and pass `extension_path` instead.
- The key is written but captchas are not solved — confirm `manifest["nopecha"]["key"]` in the Extension Directory's `manifest.json` holds your key, confirm the extension appears at `chrome://extensions`, and confirm the key is active on your NopeCHA dashboard. This package only writes the Nopecha Manifest Config; solving runs on NopeCHA's servers.

## Terms of Use

This package only edits local extension configuration. NopeCHA's [terms of service](https://nopecha.com/terms) still apply to your API key and usage, and the terms of any site you automate still apply to that site. Automate only sites you are authorized to test.
