from __future__ import annotations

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

    deleted = dedupe_blogger_topics(blogger, bid, rows)
    remaining = _duplicate_title_count(_list_all_posts(blogger, bid))
    if remaining:
        raise RuntimeError(f"Blogger archive cleanup verification failed: {remaining} exact duplicate title(s) remain.")

    duplicate_image_ids = duplicate_blogger_hero_image_post_ids(blogger, bid)
    row_by_post_id = {
        str(row.get("Blogger Post ID", "") or "").strip(): (index + 2, row)
        for index, row in enumerate(rows)
        if str(row.get("Blogger Status", "") or "").strip().upper() == "PUBLISHED"
        and str(row.get("Blogger Post ID", "") or "").strip()
    }

    repaired = 0
    unresolved = []
    for post_id in sorted(duplicate_image_ids):
        matched = row_by_post_id.get(post_id)
        if not matched:
            unresolved.append(post_id)
            print(f"Blogger image duplicate has no matching published sheet row; post={post_id}")
            continue
        row_number, row = matched
        try:
            new_url, score, image_sha = _repair_existing_blogger_post_image(
                blogger, bid, post_id, row_number, row
            )
            verified = blogger.posts().get(blogId=bid, postId=post_id).execute()
            if new_url not in str(verified.get("content", "") or ""):
                raise RuntimeError("Blogger read-back did not confirm the replacement image URL.")
            permalink = str(verified.get("url", "") or row.get("Blogger URL", "")).strip()
            update_row(sheets_service, config["sheet_id"], sheet_name, row_number, {
                "Blogger Image URL": new_url,
                "Blogger Image QA Status": "PASS",
                "Blogger Image QA Score": str(score),
                "Blogger Image SHA256": image_sha,
                "Blogger URL": permalink,
                "Blogger Last Error": "",
            })
            repaired += 1
            print(f"Blogger duplicate hero repaired and verified: post={post_id}; score={score}; url={permalink}")
        except Exception as exc:
            unresolved.append(post_id)
            print(f"Blogger duplicate hero repair failed: post={post_id}; error={exc}")

    if unresolved:
        raise RuntimeError(
            "Blogger archive cleanup finished with unresolved repeated hero images: "
            + ", ".join(unresolved[:20])
        )

    remaining_image_ids = duplicate_blogger_hero_image_post_ids(blogger, bid)
    if remaining_image_ids:
        raise RuntimeError(
            "Blogger repeated hero image verification failed after repair: "
            + ", ".join(sorted(remaining_image_ids)[:20])
        )

    print(
        "BLOGGER_ARCHIVE_CLEANUP_COMPLETE: "
        f"deleted_duplicate_posts={deleted}; remaining_duplicate_titles={remaining}; "
        f"repaired_duplicate_hero_images={repaired}; unresolved_images={len(unresolved)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
