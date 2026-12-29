"""Load the NOPEcha Automation Build in Selenium.

Install from this checkout:
    uv sync
    uv pip install selenium
Run:
    export NOPECHA_API_KEY="your-key"
    uv run python examples/selenium_example.py

Or, once nopecha-extension>=0.0.3 is on PyPI:
    pip install selenium "nopecha-extension>=0.0.3"
    python examples/selenium_example.py

Set NOPECHA_EXTENSION_PATH to an unpacked Automation Build directory to skip
the download. Branded Google Chrome 137+ ignores --load-extension; use
Chromium or Chrome for Testing, and optionally set CHROME_BINARY to its
executable path. Chromium extensions require a headful browser.

The extension directory, including one set via NOPECHA_EXTENSION_PATH, is
patched in place and its manifest.json will contain the written API key. Do
not commit it.
"""

import os

from selenium import webdriver

from nopecha_extension import Nopecha


def main() -> None:
    ext = Nopecha(
        api_key=os.environ["NOPECHA_API_KEY"],
        extension_path=os.environ.get("NOPECHA_EXTENSION_PATH") or None,
    )

    options = webdriver.ChromeOptions()
    if os.environ.get("CHROME_BINARY"):
        options.binary_location = os.environ["CHROME_BINARY"]
    options.add_argument(ext.load())
    driver = webdriver.Chrome(options=options)
    try:
        driver.get("https://example.com/")
        print(driver.title)
        input("Press Enter to close the browser...")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
