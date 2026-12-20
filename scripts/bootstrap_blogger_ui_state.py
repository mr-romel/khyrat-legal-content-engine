from __future__ import annotations

import base64
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

OUTPUT = Path("generated/blogger/browser-state.json")
BLOGGER_POSTS_URL = "https://www.blogger.com/blog/posts"


def _page_info(page) -> tuple[str, str]:
    try:
        url = page.url
    except Exception:
        url = "<unavailable>"
    try:
        title = page.title()
    except Exception:
        title = "<unavailable>"
    return url, title


def _is_blogger_posts_url(url: str) -> bool:
    """Accept Blogger's normal and draft dashboard hosts after Google redirects."""
    try:
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower()
        path = parsed.path.rstrip("/")
    except Exception:
        return False

    is_blogger_host = host == "blogger.com" or host.endswith(".blogger.com")
    is_posts_path = path == "/blog/posts" or path.startswith("/blog/posts/")
    return is_blogger_host and is_posts_path


def _goto_blogger_posts(page) -> None:
    try:
        page.goto(BLOGGER_POSTS_URL, wait_until="commit", timeout=60000)
    except Exception as exc:
        # Blogger may redirect www.blogger.com to draft.blogger.com while
        # the original navigation is still being committed. That is expected.
        url, _ = _page_info(page)
        if not _is_blogger_posts_url(url):
            raise
        print(f"Blogger dashboard navigation continued after an accepted redirect: {exc!r}")

    try:
        page.wait_for_load_state("domcontentloaded", timeout=30000)
    except PlaywrightTimeoutError:
        pass

    url, _ = _page_info(page)
    if not _is_blogger_posts_url(url):
        raise RuntimeError(f"Blogger dashboard navigation ended at unexpected URL: {url}")


def main() -> int:
    print("Opening installed Google Chrome. Sign in with the Google account that owns the target Blogger blog.")
    print("If Chrome is already open, close all Chrome windows before continuing.")

    playwright = sync_playwright().start()
    browser = None

    try:
        try:
            browser = playwright.chromium.launch(
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
            )
        except Exception as exc:
            print("\nCould not start installed Chrome.")
            print("Make sure Google Chrome is installed, then run:")
            print("python -m playwright install chrome")
            print(f"\nDetails: {exc}")
            return 1

        context = browser.new_context(locale="ar-EG")
        page = context.new_page()

        try:
            page.goto(
                "https://www.blogger.com/",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            input("Complete Google/Blogger login in Chrome, then press Enter here...")

            _goto_blogger_posts(page)
            input("Confirm that the Blogger dashboard is visible, then press Enter here...")

            OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            context.storage_state(path=str(OUTPUT))

            encoded = base64.b64encode(OUTPUT.read_bytes()).decode("ascii")

            print("\nCreated:", OUTPUT)
            print("\nGitHub Actions secret value for BLOGGER_UI_STORAGE_STATE_B64:")
            print(encoded)
            print("\nDo not commit or paste the decoded storage state into the repository.")

            browser.close()
            browser = None
            print("\n===== BLOGGER BOOTSTRAP COMPLETE =====")
            print("Browser state was saved successfully.")
            print("The CMD window will stay open so you can review the result.")
            input("Press Enter to close this window...")
            return 0

        except Exception as exc:
            url, title = _page_info(page)
            print("\n===== BLOGGER BOOTSTRAP ERROR =====")
            print(f"Exception type: {type(exc).__name__}")
            print(f"Exception: {exc!r}")
            print(f"Current URL: {url}")
            print(f"Page title: {title}")
            print("===================================")
            print("\nChrome is being left open so the failure can be inspected.")
            print("Press Ctrl+C when you are finished inspecting Chrome.")
            while True:
                input()
    finally:
        if browser is None:
            playwright.stop()
        else:
            try:
                browser.close()
            except Exception:
                pass
            playwright.stop()


if __name__ == "__main__":
    raise SystemExit(main())
