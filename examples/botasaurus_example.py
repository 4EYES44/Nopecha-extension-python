"""Load the NOPEcha Automation Build in Botasaurus.

Install: pip install botasaurus nopecha-extension
Run:
    export NOPECHA_API_KEY="your-key"
    python examples/botasaurus_example.py

Set NOPECHA_EXTENSION_PATH to an unpacked Automation Build directory to skip
the download.
"""

import os

from botasaurus.browser import Driver, browser

from nopecha_extension import Nopecha

ext = Nopecha(
    api_key=os.environ["NOPECHA_API_KEY"],
    extension_path=os.environ.get("NOPECHA_EXTENSION_PATH") or None,
)


@browser(extensions=[ext])
def open_example(driver: Driver, data):
    driver.get("https://example.com/")
    driver.prompt()


if __name__ == "__main__":
    open_example()
