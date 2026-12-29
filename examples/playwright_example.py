"""Load the NOPEcha Automation Build in Playwright.

Install: pip install playwright nopecha-extension
         playwright install chromium
Run:
    export NOPECHA_API_KEY="your-key"
    python examples/playwright_example.py

Set NOPECHA_EXTENSION_PATH to an unpacked Automation Build directory to skip
the download. Chromium loads extensions only in a headful persistent context.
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
                channel="chromium",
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
            finally:
                context.close()


if __name__ == "__main__":
    main()
