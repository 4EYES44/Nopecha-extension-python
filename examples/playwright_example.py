"""Load the NOPEcha Automation Build in Playwright.

Install from this checkout:
    uv sync
    uv pip install playwright
    uv run playwright install chromium
Run:
    export NOPECHA_API_KEY="your-key"
    uv run python examples/playwright_example.py

Or, install from PyPI:
    pip install playwright "nopecha-extension>=0.0.3"
    playwright install chromium
    python examples/playwright_example.py

Set NOPECHA_EXTENSION_PATH to an unpacked Automation Build directory to skip
the download. Chromium loads extensions only in a persistent context. Keep
channel="chromium" (Playwright's bundled Chromium): branded Google Chrome 137+
ignores --load-extension, so channel="chrome" silently fails to load the
extension. Chrome for Testing still honors the flag.

The extension directory, including one set via NOPECHA_EXTENSION_PATH, is
patched in place and its manifest.json will contain the written API key. Do
not commit it.
"""

import os
import tempfile

from playwright.sync_api import sync_playwright

from nopecha_extension import Nopecha


def main() -> None:
    ext = Nopecha(
        api_key=os.environ["NOPECHA_API_KEY"],
        extension_path=os.environ.get("NOPECHA_EXTENSION_PATH") or None,
    )
    extension_dir = ext.load(with_command_line_option=False)

    with sync_playwright() as p:
        with tempfile.TemporaryDirectory() as user_data_dir:
            context = p.chromium.launch_persistent_context(
                user_data_dir,
                channel="chromium",  # bundled Chromium; "chrome" ignores --load-extension
                headless=False,
                args=[
                    f"--disable-extensions-except={extension_dir}",
                    f"--load-extension={extension_dir}",
                ],
            )
            try:
                page = context.new_page()
                page.goto("https://example.com/")
                print(page.title())
                input("Press Enter to close the browser...")
            finally:
                context.close()


if __name__ == "__main__":
    main()
