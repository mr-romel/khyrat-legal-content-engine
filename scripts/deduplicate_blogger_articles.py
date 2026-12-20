from __future__ import annotations

import hashlib
import json
import re
import os
from pathlib import Path
from html.parser import HTMLParser

from blogger_publisher import DEFAULT_BLOG_URL, blog_id, service


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


def canonical_body(html: str) -> str:
    parser = VisibleText()
    parser.feed(html or "")
    text = " ".join(" ".join(parser.parts).split())
    # Ignore invisible formatting differences only; do not use fuzzy similarity.
    return text.strip()


def main() -> int:
    svc = service()
    bid = blog_id(svc, __import__("os").getenv("BLOGGER_URL", DEFAULT_BLOG_URL).strip())
    posts = []
    page = None
    while True:
        args = dict(blogId=bid, status="LIVE", fetchBodies=True, maxResults=500, orderBy="PUBLISHED")
        if page:
            args["pageToken"] = page
        batch = svc.posts().list(**args).execute()
        posts.extend(batch.get("items") or [])
        page = batch.get("nextPageToken")
        if not page:
            break

    groups = {}
    skipped_short = 0
    for post in posts:
        body = canonical_body(str(post.get("content") or ""))
        # Short bodies are too risky to classify as duplicates.
        if len(body) < 500:
            skipped_short += 1
            continue
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        groups.setdefault(digest, []).append(post)

    duplicate_groups = [(digest, items) for digest, items in groups.items() if len(items) > 1]
    print(f"LIVE_POSTS={len(posts)} EXACT_DUPLICATE_GROUPS={len(duplicate_groups)} SHORT_OR_EMPTY_SKIPPED={skipped_short}")
    drafted = 0
    audit = []
    backup_root = Path(os.getenv("BLOGGER_DEDUPE_BACKUP_DIR", "artifacts/blogger-exact-duplicate-backups"))
    backup_root.mkdir(parents=True, exist_ok=True)

    def keeper_rank(post):
        title = str(post.get("title") or "").strip()
        content = str(post.get("content") or "")
        internal_links = len(re.findall(r"""href=["']https?://askmahmoudkhyrat\\.blogspot\\.com""", content, re.I))
        title_length = len(title)
        title_shape = 1 if 28 <= title_length <= 65 else 0
        title_distance = abs(title_length - 48)
        # Exact-body copies carry identical substance. Prefer the copy with
        # stronger internal navigation and a search-friendly title, then the
        # oldest URL as the deterministic tie-breaker.
        return (-internal_links, -title_shape, title_distance,
                str(post.get("published") or ""), str(post.get("id") or ""))

    for digest, items in duplicate_groups:
        items.sort(key=keeper_rank)
        keeper = items[0]
        keeper_id = str(keeper.get("id") or "").strip()
        keeper_body = canonical_body(str(keeper.get("content") or ""))
        print(f"KEEP id={keeper_id} title={keeper.get('title')}")
        for duplicate in items[1:]:
            duplicate_id = str(duplicate.get("id") or "").strip()
            if not duplicate_id or duplicate_id == keeper_id:
                continue
            # Re-fetch both posts before changing status. Exact visible body
            # equality is mandatory; title similarity alone is never enough.
            fresh = svc.posts().get(blogId=bid, postId=duplicate_id, fetchBody=True).execute()
            fresh_keeper = svc.posts().get(blogId=bid, postId=keeper_id, fetchBody=True).execute()
            fresh_body = canonical_body(str(fresh.get("content") or ""))
            current_keeper_body = canonical_body(str(fresh_keeper.get("content") or ""))
            if not fresh_body or fresh_body != current_keeper_body or fresh_body != keeper_body:
                print(f"SKIP_CHANGED id={duplicate_id} title={duplicate.get('title')}")
                continue

            backup = {
                "drafted_id": duplicate_id,
                "drafted_title": str(fresh.get("title") or ""),
                "drafted_url": str(fresh.get("url") or ""),
                "published": str(fresh.get("published") or ""),
                "original_content": str(fresh.get("content") or ""),
                "canonical_id": keeper_id,
                "canonical_title": str(fresh_keeper.get("title") or ""),
                "canonical_url": str(fresh_keeper.get("url") or ""),
                "body_sha256": digest,
            }
            backup_path = backup_root / f"post-{duplicate_id}.json"
            backup_path.write_text(json.dumps(backup, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
            svc.posts().revert(blogId=bid, postId=duplicate_id).execute()
            verified = svc.posts().get(blogId=bid, postId=duplicate_id, fetchBody=True).execute()
            if str(verified.get("status") or "").upper() != "DRAFT":
                raise RuntimeError(
                    f"Exact duplicate status change could not be verified for post {duplicate_id}; "
                    "backup was retained and the workflow stopped."
                )
            drafted += 1
            audit.append({
                "drafted_id": duplicate_id,
                "drafted_title": str(fresh.get("title") or ""),
                "drafted_url": str(fresh.get("url") or ""),
                "kept_id": keeper_id,
                "kept_title": str(fresh_keeper.get("title") or ""),
                "kept_url": str(fresh_keeper.get("url") or ""),
                "body_sha256": digest,
                "backup": str(backup_path),
            })
            print(f"MOVED_EXACT_DUPLICATE_TO_DRAFT id={duplicate_id} kept={keeper_id} sha256={digest}")
    report = {
        "live_posts_scanned": len(posts),
        "exact_duplicate_groups": len(duplicate_groups),
        "moved_to_draft_exact_duplicates": drafted,
        "short_or_empty_skipped": skipped_short,
        "audit": audit,
    }
    report_path = backup_root / "dedupe-report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
