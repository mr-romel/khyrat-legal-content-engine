from __future__ import annotations

import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

OUTPUT_DIR = Path("generated/blogger")
STATE_PATH = OUTPUT_DIR / "browser-state.json"
B64_PATH = OUTPUT_DIR / "browser-state.b64"


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        # Use the locally installed, branded Google Chrome instead of Playwright's bundled Chromium.
        # Google may reject sign-in attempts from automation-oriented Chromium builds.
        browser = playwright.chromium.launch(channel="chrome", headless=False)
        try:
            context = browser.new_context(locale="en-GB", viewport={"width": 1440, "height": 1000})
            page = context.new_page()
            page.goto("https://www.blogger.com/", wait_until="domcontentloaded", timeout=60000)
            print("\nA browser window is open. Sign in to the Google account that owns the Blogger blog.")
            print("Complete any 2-step verification, then return here and press Enter.")
            input()
            page.goto("https://www.blogger.com/blog/posts", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1800)
            body = page.locator("body").inner_text(timeout=5000)
            if "accounts.google.com" in page.url or (
                "Choose an account" in body and "Signed out" in body
            ):
                raise RuntimeError("Blogger still shows a signed-out Google account chooser; no session file was saved.")
            if "blogger.com" not in page.url:
                raise RuntimeError(f"Expected Blogger after sign-in; current URL is {page.url}")

            context.storage_state(path=str(STATE_PATH))
            encoded = base64.b64encode(STATE_PATH.read_bytes()).decode("ascii")
            B64_PATH.write_text(encoded, encoding="ascii")
            print("\nBlogger session captured successfully.")
            print(f"Local session file: {STATE_PATH}")
            print(f"Base64 secret file: {B64_PATH}")
            print("\nCopy the contents of browser-state.b64 directly into the GitHub Actions secret:")
            print("BLOGGER_UI_STORAGE_STATE_B64")
            print("Do NOT paste the value into ChatGPT, commit it, or send it to anyone.")
            return 0
        finally:
            browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
