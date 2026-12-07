from __future__ import annotations

import html
import re

from blogger_publisher import blog_id, service as blogger_service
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
    deleted = dedupe_blogger_topics(blogger, bid, rows)
    posts_after = _list_all_posts(blogger, bid)
    after_by_id = {str(item.get("id", "")).strip(): item for item in posts_after if str(item.get("id", "")).strip()}
    remaining = _duplicate_title_count(posts_after)
    if remaining:
        raise RuntimeError(f"Blogger archive cleanup verification failed: {remaining} exact duplicate title(s) remain.")

    # Rows whose duplicate Blogger post was removed must point to the retained
    # canonical post. Otherwise the normal publisher would see an empty Blogger
    # status and recreate the duplicate on its next poll.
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
            "Blogger Last Error": "Duplicate archive copy removed; row now references the retained canonical Blogger post.",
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

    print(
        "BLOGGER_ARCHIVE_CLEANUP_BATCH_COMPLETE: "
        f"deleted_duplicate_posts={deleted}; remaining_duplicate_titles={remaining}; "
        f"repaired_duplicate_hero_images={repaired}; attempted_image_repairs={attempted}; pending_image_repairs={pending_image_repairs}; "
        f"unresolved_images={len(unresolved)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
