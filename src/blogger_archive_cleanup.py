from __future__ import annotations

import hashlib
import html
import json
import re
import tempfile
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image

from blogger_publisher import blog_id, service as blogger_service, upload_blogger_image
from blogger_worker import dedupe_blogger_topics, duplicate_blogger_hero_image_post_ids, _repair_existing_blogger_post_image
from config import load_blogger_config
from sheets import create_service, ensure_headers, get_values, row_to_dict, update_row


def _title_key(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip().casefold()
    text = re.sub(r"[إأآٱ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    text = re.sub(r"[\u064b-\u065f\u0670ـ]", "", text)
    return re.sub(r"[^\w\s]", " ", text).strip()



def _article_plain_text(content_html: str) -> str:
    """Decode Blogger-escaped markup before stripping tags so schema wrappers never leak into image prompts."""
    decoded = html.unescape(str(content_html or ""))
    decoded = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", decoded, flags=re.I | re.S)
    decoded = re.sub(r"<!--[\s\S]*?-->", " ", decoded)
    decoded = re.sub(r"<[^>]+>", " ", decoded)
    decoded = re.sub(r"\s+", " ", decoded)
    return decoded.strip()


def _list_all_posts(service, bid: str) -> list[dict]:
    posts = []
    token = None
    while True:
        kwargs = {"blogId": bid, "maxResults": 500, "fetchBodies": True}
        if token:
            kwargs["pageToken"] = token
        data = service.posts().list(**kwargs).execute()
        posts.extend(data.get("items", []) or [])
        token = data.get("nextPageToken")
        if not token:
            return posts


def _duplicate_title_count(posts: list[dict]) -> int:
    counts: dict[str, int] = {}
    for post in posts:
        key = _title_key(post.get("title", ""))
        if key:
            counts[key] = counts.get(key, 0) + 1
    return sum(max(0, count - 1) for count in counts.values())


_GITHUB_RAW_IMG_RE = re.compile(
    r"""<img\b[^>]*?\bsrc\s*=\s*(['"])(https://raw\.githubusercontent\.com/[^'"]+)\1""",
    re.IGNORECASE,
)


def _github_raw_image_urls(content: str) -> list[str]:
    """Return only HTTPS raw.githubusercontent.com URLs used by image src attributes."""
    urls = []
    seen = set()
    for match in _GITHUB_RAW_IMG_RE.finditer(str(content or "")):
        url = match.group(2).strip()
        if urlparse(url).hostname != "raw.githubusercontent.com" or url in seen:
            continue
        seen.add(url)
        urls.append(url)
    return urls


def _download_github_image_to_file(url: str, directory: Path) -> Path:
    response = requests.get(
        url,
        headers={"Accept": "image/*", "User-Agent": "KhyratLegalImageMigration/1.0"},
        timeout=(10, 60),
        allow_redirects=True,
    )
    response.raise_for_status()
    if urlparse(str(response.url or url)).hostname != "raw.githubusercontent.com":
        raise RuntimeError("GitHub image URL redirected outside raw.githubusercontent.com.")
    content_type = str(response.headers.get("content-type", "")).split(";", 1)[0].strip().lower()
    if not content_type.startswith("image/") or not response.content:
        raise RuntimeError(f"GitHub source did not return image bytes (content-type={content_type or 'missing'}).")
    if len(response.content) > 15 * 1024 * 1024:
        raise RuntimeError("GitHub image exceeds the 15 MB migration limit.")

    digest = hashlib.sha256(response.content).hexdigest()[:20]
    image = Image.open(BytesIO(response.content))
    image.load()
    if image.width < 1 or image.height < 1 or image.width * image.height > 40_000_000:
        raise RuntimeError("GitHub image dimensions are invalid or exceed the migration safety limit.")
    fmt = str(image.format or "").upper()
    if fmt == "JPEG":
        suffix = ".jpg"
        payload = response.content
    elif fmt == "PNG":
        suffix = ".png"
        payload = response.content
    else:
        suffix = ".png"
        buffer = BytesIO()
        image.convert("RGBA").save(buffer, format="PNG", optimize=True)
        payload = buffer.getvalue()

    path = directory / f"github-{digest}{suffix}"
    path.write_bytes(payload)
    return path


def migrate_github_raw_images(
    posts: list[dict],
    svc,
    bid: str,
    *,
    limit: int = 10,
    backup_dir: str = "artifacts/blogger-image-migration",
) -> dict[str, int]:
    """Rehost a rotating batch of GitHub Raw article images on Blogger, with backups and read-back checks."""
    candidates = [
        post for post in posts
        if str(post.get("id", "")).strip() and _github_raw_image_urls(str(post.get("content", "") or ""))
    ]
    if not candidates:
        return {"posts_scanned": len(posts), "posts_migrated": 0, "images_migrated": 0, "pending_posts": 0}

    max_posts = max(1, int(limit))
    ordered = sorted(candidates, key=lambda item: str(item.get("id", "")))
    if len(ordered) > max_posts:
        from datetime import datetime, timezone
        slot = int(datetime.now(timezone.utc).timestamp() // (4 * 60 * 60))
        start = (slot * max_posts) % len(ordered)
        ordered = ordered[start:] + ordered[:start]
    batch = ordered[:max_posts]
    backup_root = Path(backup_dir)
    backup_root.mkdir(parents=True, exist_ok=True)
    upload_cache: dict[str, str] = {}
    migrated_posts = 0
    migrated_images = 0

    with tempfile.TemporaryDirectory(prefix="khyrat-github-image-migration-") as temp:
        temp_dir = Path(temp)
        for post in batch:
            post_id = str(post.get("id", "")).strip()
            original = str(post.get("content", "") or "")
            urls = _github_raw_image_urls(original)
            replacements: dict[str, str] = {}
            try:
                for url in urls:
                    if url in upload_cache:
                        replacements[url] = upload_cache[url]
                        continue
                    local_path = _download_github_image_to_file(url, temp_dir)
                    hosted_url = upload_blogger_image(str(local_path))
                    if not hosted_url.startswith("https://"):
                        raise RuntimeError("Blogger image upload did not return an HTTPS URL.")
                    upload_cache[url] = hosted_url
                    replacements[url] = hosted_url

                updated = original
                for old_url, new_url in replacements.items():
                    updated = updated.replace(old_url, new_url)
                if updated == original:
                    continue

                backup = {
                    "post_id": post_id,
                    "title": str(post.get("title", "") or ""),
                    "url": str(post.get("url", "") or ""),
                    "original_content": original,
                    "replacement_map": replacements,
                }
                backup_path = backup_root / f"post-{post_id}.json"
                backup_path.write_text(json.dumps(backup, ensure_ascii=False, indent=2), encoding="utf-8")

                svc.posts().patch(blogId=bid, postId=post_id, body={"content": updated}).execute()
                verified = svc.posts().get(blogId=bid, postId=post_id).execute()
                verified_content = str(verified.get("content", "") or "")
                if any(new_url not in verified_content or old_url in verified_content for old_url, new_url in replacements.items()):
                    raise RuntimeError("Blogger read-back did not confirm every image URL replacement.")
                migrated_posts += 1
                migrated_images += len(replacements)
                print(
                    f"Blogger GitHub image migration verified: post={post_id}; "
                    f"images={len(replacements)}; backup={backup_path}"
                )
            except Exception as exc:
                print(f"Blogger GitHub image migration deferred: post={post_id}; error={exc}")

    pending = max(0, len(candidates) - migrated_posts)
    print(
        "BLOGGER_GITHUB_IMAGE_MIGRATION_BATCH_COMPLETE: "
        f"posts_scanned={len(posts)}; candidate_posts={len(candidates)}; "
        f"posts_migrated={migrated_posts}; images_migrated={migrated_images}; "
        f"pending_candidate_posts={pending}; batch_limit={max_posts}"
    )
    return {
        "posts_scanned": len(posts),
        "posts_migrated": migrated_posts,
        "images_migrated": migrated_images,
        "pending_posts": pending,
    }


def main() -> int:
    config = load_blogger_config()
    if not config["enabled"]:
        print("Blogger disabled; archive cleanup skipped.")
        return 0

    sheets_service = create_service(config["service_account_info"])
    sheet_name = config["sheet_range"].split("!", 1)[0]
    ensure_headers(sheets_service, config["sheet_id"], sheet_name)
    values = get_values(sheets_service, config["sheet_id"], config["sheet_range"])
    if not values:
        print("Blogger archive cleanup: sheet is empty; nothing to reconcile.")
        return 0
    headers = values[0]
    rows = [row_to_dict(row, headers) for row in values[1:]]

    blogger = blogger_service()
    bid = blog_id(blogger, config["blogger_url"])

    posts_before = _list_all_posts(blogger, bid)
    before_by_id = {str(item.get("id", "")).strip(): item for item in posts_before if str(item.get("id", "")).strip()}
    moved_to_draft = dedupe_blogger_topics(blogger, bid, rows)
    posts_after = _list_all_posts(blogger, bid)
    after_by_id = {str(item.get("id", "")).strip(): item for item in posts_after if str(item.get("id", "")).strip()}
    remaining = _duplicate_title_count(posts_after)
    if remaining:
        print(
            f"Blogger archive review notice: {remaining} title-collision group(s) remain. "
            "Posts with different body content were preserved; title similarity alone is not a safe deletion/draft criterion."
        )

    # Rows whose exact duplicate Blogger post was moved to Draft must point to
    # the retained live copy. Otherwise the normal publisher could recreate it.
    canonical_by_title: dict[str, dict] = {}
    for item in sorted(posts_after, key=lambda post: str(post.get("published", "") or post.get("updated", ""))):
        key = _title_key(item.get("title", ""))
        if key:
            canonical_by_title.setdefault(key, item)
    reconciled_rows = 0
    for row_number, row in enumerate(rows, start=2):
        old_id = str(row.get("Blogger Post ID", "") or "").strip()
        if not old_id or old_id in after_by_id or old_id not in before_by_id:
            continue
        removed_post = before_by_id[old_id]
        canonical = canonical_by_title.get(_title_key(removed_post.get("title", "")))
        if not canonical:
            continue
        canonical_id = str(canonical.get("id", "") or "").strip()
        canonical_url = str(canonical.get("url", "") or "").strip()
        update_row(sheets_service, config["sheet_id"], sheet_name, row_number, {
            "Blogger Post ID": canonical_id,
            "Blogger URL": canonical_url,
            "Blogger Search Title": str(canonical.get("title", "") or ""),
            "Blogger Status": "PUBLISHED",
            "Blogger Last Error": "Exact duplicate archive copy moved to Draft; row now references the retained live Blogger post.",
        })
        row["Blogger Post ID"] = canonical_id
        row["Blogger URL"] = canonical_url
        row["Blogger Search Title"] = str(canonical.get("title", "") or "")
        row["Blogger Status"] = "PUBLISHED"
        reconciled_rows += 1
        print(f"Blogger duplicate row reconciled to canonical post: row={row_number}; post={canonical_id}; url={canonical_url}")

    print(f"Blogger duplicate sheet rows reconciled: {reconciled_rows}")
    duplicate_image_ids = duplicate_blogger_hero_image_post_ids(blogger, bid)
    row_by_post_id = {
        str(row.get("Blogger Post ID", "") or "").strip(): (index + 2, row)
        for index, row in enumerate(rows)
        if str(row.get("Blogger Status", "") or "").strip().upper() == "PUBLISHED"
        and str(row.get("Blogger Post ID", "") or "").strip()
    }

    repaired = 0
    attempted = 0
    unresolved = []
    processed_ids: set[str] = set()
    max_repairs = 20
    ordered_duplicate_ids = sorted(duplicate_image_ids)
    # Rotate the bounded repair batch every four-hour schedule slot so one
    # unavailable image/provider cannot starve later duplicate posts.
    if len(ordered_duplicate_ids) > max_repairs:
        from datetime import datetime, timezone
        batch_slot = int(datetime.now(timezone.utc).timestamp() // (4 * 60 * 60))
        start_index = (batch_slot * max_repairs) % len(ordered_duplicate_ids)
        ordered_duplicate_ids = ordered_duplicate_ids[start_index:] + ordered_duplicate_ids[:start_index]
    for index, post_id in enumerate(ordered_duplicate_ids):
        if attempted >= max_repairs:
            break
        matched = row_by_post_id.get(post_id)
        if matched:
            row_number, row = matched
            persist_sheet_row = True
        else:
            # Legacy Blogger posts may predate the current Sheet queue. Rebuild
            # a minimal topic/content context from the live article so its image
            # can still be repaired rather than silently left duplicated.
            post_record = after_by_id.get(post_id)
            if not post_record:
                unresolved.append(post_id)
                print(f"Blogger image duplicate no longer exists in the live archive; post={post_id}")
                continue
            topic = str(post_record.get("title", "") or "").strip()
            content_html = str(post_record.get("content", "") or "")
            content_text = _article_plain_text(content_html)
            row_number = 900000 + index
            row = {
                "ID": f"legacy-archive-{post_id}",
                "الموضوع": topic,
                "المحتوى": content_text,
                "Blogger Post ID": post_id,
                "Blogger URL": str(post_record.get("url", "") or ""),
            }
            persist_sheet_row = False
        attempted += 1
        try:
            new_url, score, image_sha = _repair_existing_blogger_post_image(
                blogger, bid, post_id, row_number, row
            )
            verified = blogger.posts().get(blogId=bid, postId=post_id).execute()
            if new_url not in str(verified.get("content", "") or ""):
                raise RuntimeError("Blogger read-back did not confirm the replacement image URL.")
            permalink = str(verified.get("url", "") or row.get("Blogger URL", "")).strip()
            if persist_sheet_row:
                update_row(sheets_service, config["sheet_id"], sheet_name, row_number, {
                    "Blogger Image URL": new_url,
                    "Blogger Image QA Status": "PASS",
                    "Blogger Image QA Score": str(score),
                    "Blogger Image SHA256": image_sha,
                    "Blogger URL": permalink,
                    "Blogger Last Error": "",
                })
            repaired += 1
            processed_ids.add(post_id)
            print(f"Blogger duplicate hero repaired and verified: post={post_id}; score={score}; url={permalink}; sheet_row={persist_sheet_row}")
        except Exception as exc:
            unresolved.append(post_id)
            print(f"Blogger duplicate hero repair failed: post={post_id}; error={exc}")

    if unresolved:
        print(
            "Blogger image repairs deferred for a later rotating batch/provider retry: "
            + ", ".join(unresolved[:20])
        )

    remaining_image_ids = duplicate_blogger_hero_image_post_ids(blogger, bid)
    failed_processed = processed_ids.intersection(remaining_image_ids)
    if failed_processed:
        raise RuntimeError(
            "Blogger repeated hero image verification failed after repair: "
            + ", ".join(sorted(failed_processed)[:20])
        )
    pending_image_repairs = len(remaining_image_ids)
    if pending_image_repairs:
        print(
            f"Blogger archive image cleanup is continuing in batches: "
            f"repaired_this_run={repaired}; pending={pending_image_repairs}; "
            f"next_batch_limit={max_repairs}."
        )

    # Rehost original GitHub Raw images on Blogger in a separate bounded batch.
    # This preserves the exact image while removing the external-host dependency.
    fresh_posts = _list_all_posts(blogger, bid)
    migration = migrate_github_raw_images(
        fresh_posts,
        blogger,
        bid,
        limit=10,
        backup_dir="artifacts/blogger-image-migration",
    )

    print(
        "BLOGGER_ARCHIVE_CLEANUP_BATCH_COMPLETE: "
        f"moved_to_draft_exact_duplicates={moved_to_draft}; remaining_title_collisions={remaining}; "
        f"repaired_duplicate_hero_images={repaired}; attempted_image_repairs={attempted}; pending_image_repairs={pending_image_repairs}; "
        f"unresolved_images={len(unresolved)}; github_image_posts_migrated={migration['posts_migrated']}; "
        f"github_images_migrated={migration['images_migrated']}; github_image_posts_pending={migration['pending_posts']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
