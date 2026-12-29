"""Load the NOPEcha Automation Build in Selenium.

Install: pip install selenium nopecha-extension
Run:
    export NOPECHA_API_KEY="your-key"
    python examples/selenium_example.py

Set NOPECHA_EXTENSION_PATH to an unpacked Automation Build directory to skip
the download. Chromium extensions require a headful browser.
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
    options.add_argument(ext.load())
    driver = webdriver.Chrome(options=options)
    try:
        driver.get("https://example.com/")
        print(driver.title)
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
