"""Load the NOPEcha Automation Build in Botasaurus.

Install from this checkout:
    uv sync
    uv pip install botasaurus
Run:
    export NOPECHA_API_KEY="your-key"
    uv run python examples/botasaurus_example.py

Or, once nopecha-extension>=0.0.3 is on PyPI:
    pip install botasaurus "nopecha-extension>=0.0.3"
    python examples/botasaurus_example.py

Set NOPECHA_EXTENSION_PATH to an unpacked Automation Build directory to skip
the download. Branded Google Chrome 137+ ignores --load-extension; use
Chromium or Chrome for Testing, and optionally set CHROME_BINARY to its
executable path.

The extension directory, including one set via NOPECHA_EXTENSION_PATH, is
patched in place and its manifest.json will contain the written API key. Do
not commit it.
"""

import os

from botasaurus.browser import Driver, browser

from nopecha_extension import Nopecha

ext = Nopecha(
    api_key=os.environ["NOPECHA_API_KEY"],
    extension_path=os.environ.get("NOPECHA_EXTENSION_PATH") or None,
)


@browser(
    extensions=[ext],
    chrome_executable_path=os.environ.get("CHROME_BINARY") or None,
)
def open_example(driver: Driver, data):
    driver.get("https://example.com/")
    driver.prompt()


if __name__ == "__main__":
    open_example()
