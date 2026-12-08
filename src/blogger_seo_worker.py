from __future__ import annotations

import base64
import html
import json
import os
import re
import requests
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from config import load_blogger_config
from blogger_publisher import blog_id
from sheets import create_service, ensure_headers, get_values, row_to_dict, update_row

BLOGGER_EDIT_URL = "https://www.blogger.com/blog/post/edit/{blog_id}/{post_id}?hl=ar"
STORAGE_STATE_FILE = Path(os.getenv("BLOGGER_UI_STORAGE_STATE_FILE", "generated/blogger/browser-state.json"))
META_MAX = 180


def _storage_state() -> dict:
    raw = os.getenv("BLOGGER_UI_STORAGE_STATE_B64", "").strip()
    if raw:
        return json.loads(base64.b64decode(raw).decode("utf-8"))
    path = STORAGE_STATE_FILE
    if path.is_file() and path.stat().st_size:
        return json.loads(path.read_text(encoding="utf-8"))
    raise RuntimeError(
        "BLOGGER_UI_STORAGE_STATE_B64 is missing. Create a Playwright storage state "
        "while signed in to the Blogger account and store it as a GitHub Actions secret."
    )


def _clean(value: str) -> str:
    return " ".join(str(value or "").split()).strip()

def _is_google_login_url(url: str) -> bool:
    """Return True when Blogger redirected the editor to Google's sign-in flow."""
    return "accounts.google.com" in str(url or "").casefold()


def _safe_description(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", str(value or ""))
    value = _clean(value)
    return value[:META_MAX].strip()


def _find_description(page):
    # Blogger changes its labels and panel markup between UI experiments/locales.
    # Try accessible names first, then common input attributes and finally
    # visible editable controls inside the post-settings panel.
    patterns = [
        re.compile(r"search\s*description|وصف\s*البحث|وصف.*البحث", re.I),
        re.compile(r"meta.*description|description.*search|وصف.*محركات البحث", re.I),
    ]
    for pattern in patterns:
        for role in ("textbox", "combobox", "input"):
            try:
                locator = page.get_by_role(role, name=pattern)
                if locator.count():
                    for i in range(min(locator.count(), 8)):
                        candidate = locator.nth(i)
                        if candidate.is_visible() and candidate.is_enabled():
                            return candidate
            except Exception:
                continue
    selectors = [
        'textarea[aria-label*="Search description" i]',
        'textarea[aria-label*="وصف البحث"]',
        'input[aria-label*="Search description" i]',
        'input[aria-label*="وصف البحث"]',
        '[contenteditable="true"][aria-label*="Search description" i]',
        '[contenteditable="true"][aria-label*="وصف البحث"]',
        'textarea[placeholder*="Search description" i]',
        'textarea[placeholder*="وصف البحث"]',
        'input[placeholder*="Search description" i]',
        'input[placeholder*="وصف البحث"]',
        'textarea[name*="description" i]',
        'input[name*="description" i]',
        '[contenteditable="true"][data-placeholder*="description" i]',
        '[contenteditable="true"][data-placeholder*="وصف" i]',
    ]
    # Prefer explicit accessible labels, including labels associated through
    # the HTML <label for=...> relationship.
    for pattern in patterns:
        try:
            locator = page.get_by_label(pattern)
            for i in range(min(locator.count(), 8)):
                candidate = locator.nth(i)
                if candidate.is_visible() and candidate.is_enabled():
                    return candidate
        except Exception:
            continue

    for selector in selectors:
        try:
            locator = page.locator(selector)
            for i in range(min(locator.count(), 8)):
                candidate = locator.nth(i)
                if candidate.is_visible() and candidate.is_enabled():
                    return candidate
        except Exception:
            continue

    # Blogger has changed the field from textarea to input in some editor
    # releases and sometimes drops aria-label/placeholder attributes. Inspect
    # visible editable controls and their associated labels as a final fallback.
    try:
        controls = page.locator('textarea, input:not([type="hidden"]), [contenteditable="true"]')
        for i in range(min(controls.count(), 40)):
            candidate = controls.nth(i)
            if not candidate.is_visible() or not candidate.is_enabled():
                continue
            attrs = " ".join(
                str(candidate.get_attribute(name) or "")
                for name in ("aria-label", "placeholder", "name", "title", "data-placeholder", "aria-labelledby")
            )
            if re.search(r"search.?description|description|وصف|البحث", attrs, re.I):
                return candidate
            try:
                element_id = candidate.get_attribute("id") or ""
                if element_id:
                    label = page.locator(f'label[for="{element_id}"]')
                    if label.count() and re.search(r"search.?description|description|وصف|البحث", label.first.inner_text(), re.I):
                        return candidate
            except Exception:
                pass
    except Exception:
        pass
    return None


def _open_post_settings(page):
    description = _find_description(page)
    if description:
        return description

    panel_selectors = [
        "text=Post settings",
        "text=إعدادات المشاركة",
        "text=إعدادات المنشور",
        "text=إعدادات النشر",
        'button:has-text("Post settings")',
        'button:has-text("إعدادات المشاركة")',
        '[aria-label*="Post settings" i]',
        '[aria-label*="إعدادات المشاركة"]',
    ]
    for selector in panel_selectors:
        try:
            locator = page.locator(selector)
            for index in range(min(locator.count(), 5)):
                candidate = locator.nth(index)
                if candidate.is_visible():
                    candidate.click()
                    page.wait_for_timeout(700)
                    description = _find_description(page)
                    if description:
                        return description
        except Exception:
            continue

    for selector in ("text=Search description", "text=وصف البحث"):
        try:
            locator = page.locator(selector)
            if locator.count() and locator.first.is_visible():
                locator.first.click()
                page.wait_for_timeout(500)
                description = _find_description(page)
                if description:
                    return description
        except Exception:
            continue

    for locator in page.locator('button[aria-label], [role="button"][aria-label]').all():
        try:
            aria = _clean(locator.get_attribute("aria-label") or "")
            if re.search(r"settings|إعدادات|المشاركة", aria, re.I):
                locator.click()
                page.wait_for_timeout(700)
                description = _find_description(page)
                if description:
                    return description
        except Exception:
            continue
    return None


def _fill_description(page, description: str) -> None:
    locator = _open_post_settings(page)
    if locator is None:
        raise RuntimeError("Could not locate Blogger Search Description field in the current UI.")
    locator.scroll_into_view_if_needed()
    try:
        locator.fill(description)
    except Exception:
        locator.click()
        page.keyboard.press("Control+A")
        page.keyboard.type(description)


def _read_editor_description(page) -> str:
    locator = _open_post_settings(page)
    if locator is None:
        raise RuntimeError("Could not reopen Blogger Search Description field for read-after-write verification.")
    try:
        return _clean(locator.input_value(timeout=3000))
    except Exception:
        return _clean(locator.inner_text(timeout=3000))


def _read_public_meta_http(url: str) -> str:
    if not url:
        return ""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; KhyratLegalSEO/1.0)"}
    try:
        response = requests.get(url, headers=headers, timeout=12, allow_redirects=True)
        if not response.ok or "unusual traffic" in response.text.lower() or "not a robot" in response.text.lower():
            return ""
        for tag in re.findall(r"<meta\b[^>]*>", response.text, flags=re.I):
            if not re.search(r"""\bname\s*=\s*['"]description['"]""", tag, flags=re.I):
                continue
            match = re.search(r"""\bcontent\s*=\s*(['"])(.*?)\1""", tag, flags=re.I | re.S)
            if match:
                return _clean(html.unescape(match.group(2)))
    except Exception:
        return ""
    return ""


def _click_update(page) -> None:
    candidates = [
        page.get_by_role("button", name=re.compile(r"update|تحديث|تعديل|حفظ|save|publish|نشر", re.I)),
        page.get_by_text(re.compile(r"^\s*(update|تحديث|تعديل|حفظ|save|publish|نشر)\s*$", re.I)),
    ]
    for locator in candidates:
        if locator.count():
            for i in range(min(locator.count(), 5)):
                candidate = locator.nth(i)
                try:
                    if candidate.is_visible() and candidate.is_enabled():
                        candidate.click()
                        return
                except Exception:
                    continue
    raise RuntimeError("Could not locate Blogger Save/Update control.")


def _read_public_meta(page, url: str) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; KhyratLegalSEO/1.0; +https://askmahmoudkhyrat.blogspot.com/)"
    }
    try:
        response = requests.get(url, headers=headers, timeout=18, allow_redirects=True)
        if response.status_code == 429:
            raise RuntimeError("Public Blogger page rate-limited the SEO verification request.")
        response.raise_for_status()
        for tag in re.findall(r"<meta\b[^>]*>", response.text, flags=re.I):
            if not re.search(r"""\bname\s*=\s*['"]description['"]""", tag, flags=re.I):
                continue
            match = re.search(r"""\bcontent\s*=\s*(['"])(.*?)\1""", tag, flags=re.I | re.S)
            if match:
                return _clean(html.unescape(match.group(2)))
        return ""
    except Exception:
        # Browser fallback handles transient Blogger throttling or unusual markup.
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(700)
        locator = page.locator('meta[name="description"]')
        if not locator.count():
            return ""
        return _clean(locator.first.get_attribute("content") or "")


def process_row(page, blog_id: str, row_number: int, row: dict[str, str], sheet_service, sheet_id: str, sheet_name: str) -> bool:
    post_id = _clean(row.get("Blogger Post ID", ""))
    public_url = _clean(row.get("Blogger URL", ""))
    description = _safe_description(row.get("Blogger Meta Description", ""))
    if not post_id or not description:
        return False

    update_row(sheet_service, sheet_id, sheet_name, row_number, {
        "Blogger SEO Status": "PROCESSING",
        "Blogger SEO Error": "",
    })

    edit_url = BLOGGER_EDIT_URL.format(blog_id=blog_id, post_id=post_id)
    try:
        page.goto(edit_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(800)

        if "accounts.google.com" in page.url:
            raise RuntimeError("Blogger UI session is not authenticated; storage state has expired or is invalid.")

        _fill_description(page, description)
        _click_update(page)
        page.wait_for_timeout(1200)

        # Read the saved field back from Blogger's authenticated editor.
        # Public Blogger pages can return Google's anti-bot interstitial to
        # automation; that must not be confused with a failed UI save.
        page.goto(edit_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(900)
        actual = _read_editor_description(page)
        if actual != description:
            raise RuntimeError(
                f"Editor read-after-write mismatch: expected={description!r}, actual={actual!r}"
            )

        public_meta = _read_public_meta_http(public_url) if public_url else ""
        if public_meta and public_meta != description:
            raise RuntimeError(
                f"Public meta mismatch after editor save: expected={description!r}, actual={public_meta!r}"
            )
        verification_method = "EDITOR_AND_PUBLIC_META" if public_meta == description else "EDITOR_READBACK_PUBLIC_CHECK_UNAVAILABLE"

        update_row(sheet_service, sheet_id, sheet_name, row_number, {
            "Blogger SEO Status": "VERIFIED",
            "Blogger SEO Error": "",
            "Blogger SEO Verified At": datetime.now(timezone.utc).isoformat(),
            "Blogger SEO Verification Method": verification_method,
        })
        print(f"Blogger SEO verified by {verification_method}: row={row_number}, post={post_id}")
        return True
    except (PlaywrightTimeoutError, Exception) as exc:
        error = str(exc)[:1500]
        # Capture safe UI diagnostics (never cookies, tokens, or browser storage)
        # so a Blogger markup change can be fixed from the next Actions log.
        try:
            body_text = _clean(page.locator("body").inner_text(timeout=3000))[:5000]
            print(f"Blogger SEO UI body text (diagnostic): {body_text}")
            controls = page.locator('input, textarea, [contenteditable="true"], [role="textbox"]')
            control_details = []
            for index in range(min(controls.count(), 40)):
                node = controls.nth(index)
                control_details.append({
                    "tag": node.evaluate("(el) => el.tagName"),
                    "type": node.get_attribute("type"),
                    "aria": node.get_attribute("aria-label"),
                    "placeholder": node.get_attribute("placeholder"),
                    "name": node.get_attribute("name"),
                    "title": node.get_attribute("title"),
                    "role": node.get_attribute("role"),
                })
            print(f"Blogger SEO UI controls (diagnostic): {json.dumps(control_details, ensure_ascii=False)}")
            debug_dir = Path("artifacts/blogger-seo-debug")
            debug_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(debug_dir / f"post-{post_id}.png"), full_page=True)
        except Exception as debug_exc:
            print(f"Blogger SEO UI diagnostics unavailable: {debug_exc}")
        update_row(sheet_service, sheet_id, sheet_name, row_number, {
            "Blogger SEO Status": "FAILED",
            "Blogger SEO Error": error,
        })
        print(f"Blogger SEO failed: row={row_number}, post={post_id}: {error}")
        return False


def main() -> int:
    config = load_blogger_config()
    if not config["enabled"]:
        print("Blogger publishing disabled; SEO worker skipped.")
        return 0

    storage = _storage_state()
    service = create_service(config["service_account_info"])
    sheet_name = config["sheet_range"].split("!", 1)[0]
    ensure_headers(service, config["sheet_id"], sheet_name)
    values = get_values(service, config["sheet_id"], config["sheet_range"])
    if not values:
        print("Blogger SEO worker: no sheet rows.")
        return 0

    rows = [row_to_dict(row) for row in values[1:]]
    candidates = []
    for row_number, row in enumerate(rows, start=2):
        if _clean(row.get("Blogger Status", "")).upper() != "PUBLISHED":
            continue
        status = _clean(row.get("Blogger SEO Status", "")).upper()
        if status == "VERIFIED":
            continue
        if status == "FAILED" and os.getenv("BLOGGER_SEO_RETRY_FAILED", "false").strip().lower() not in {"1", "true", "yes"}:
            continue
        if not _clean(row.get("Blogger Post ID", "")):
            continue
        if not _safe_description(row.get("Blogger Meta Description", "")):
            continue
        candidates.append((row_number, row))

    if not candidates:
        print("Blogger SEO worker: no pending posts.")
        return 0
    candidates.sort(
        key=lambda item: (
            0 if "LEGACY SEO BACKFILL" in _clean(item[1].get("ملاحظات", "")).upper() else 1,
            item[0],
        )
    )

    resolved_blog_id = _clean(config.get("blogger_blog_id", "")) or blog_id(service, config["blogger_url"])
    max_posts = max(1, int(os.getenv("BLOGGER_SEO_MAX_POSTS", "5")))
    candidates = candidates[:max_posts]
    success = 0
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(storage_state=storage, locale="ar-EG")
        page = context.new_page()
        # Validate the saved session once before touching queue status fields.
        # Expired sessions must defer the batch, not mark every candidate FAILED.
        preflight_url = BLOGGER_EDIT_URL.format(
            blog_id=resolved_blog_id,
            post_id=_clean(candidates[0][1].get("Blogger Post ID", "")),
        )
        page.goto(preflight_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(700)
        if _is_google_login_url(page.url):
            print(
                "BLOGGER_SEO_DEFERRED_AUTH_REQUIRED: Blogger UI session is expired; "
                "no sheet rows were changed. Refresh BLOGGER_UI_STORAGE_STATE_B64."
            )
            context.close()
            browser.close()
            return 0
        for row_number, row in candidates:
            if process_row(page, resolved_blog_id, row_number, row, service, config["sheet_id"], sheet_name):
                success += 1
        browser.close()

    print(f"Blogger SEO worker complete: verified={success}, attempted={len(candidates)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
