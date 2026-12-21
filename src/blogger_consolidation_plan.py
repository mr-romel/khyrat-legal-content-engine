from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from blogger_cluster_audit import build_report
from blogger_publisher import DEFAULT_BLOG_URL, _list_blogger_posts, blog_id, service

OUT = Path("artifacts/blogger-consolidation")
BACKUP = OUT / "backups"
BLOG_URL = os.getenv("BLOGGER_URL", DEFAULT_BLOG_URL).strip() or DEFAULT_BLOG_URL


def _path(url: str) -> str:
    try:
        parsed = urlparse(url)
        return parsed.path or "/"
    except Exception:
        return ""


def main() -> int:
    if not os.getenv("BLOGGER_OAUTH_JSON", "").strip():
        raise RuntimeError("BLOGGER_OAUTH_JSON is missing; refusing to run.")

    svc = service()
    bid = blog_id(svc, BLOG_URL)
    posts = _list_blogger_posts(svc, bid)
    report = build_report(posts, blog_url=BLOG_URL)
    OUT.mkdir(parents=True, exist_ok=True)
    BACKUP.mkdir(parents=True, exist_ok=True)

    # Keep complete source payloads for every candidate post. This is a read-only
    # backup operation; no Blogger mutation is performed in this workflow.
    by_id = {str(p.get("id", "")): p for p in posts}
    backup_ids: set[str] = set()
    groups = []
    redirects = []
    for index, cluster in enumerate(report["near_duplicate_clusters"], start=1):
        member_ids = [str(m["id"]) for m in cluster["members"]]
        backup_ids.update(member_ids)
        primary_id = str(cluster["provisional_primary_id"])
        primary = by_id.get(primary_id)
        if not primary:
            continue
        primary_url = str(primary.get("url", ""))
        members = []
        for member_id in member_ids:
            post = by_id.get(member_id)
            if not post:
                continue
            members.append({
                "id": member_id,
                "title": post.get("title", ""),
                "url": post.get("url", ""),
                "status": post.get("status", ""),
                "published": post.get("published", ""),
                "labels": post.get("labels", []),
                "content_chars": len(re.sub(r"<[^>]+>", " ", str(post.get("content", "")))),
            })
            if member_id != primary_id and post.get("url") and primary_url:
                redirects.append({
                    "cluster": index,
                    "source_id": member_id,
                    "source_url": post.get("url", ""),
                    "source_path": _path(str(post.get("url", ""))),
                    "target_id": primary_id,
                    "target_url": primary_url,
                    "target_path": _path(primary_url),
                    "status": "REVIEW_REQUIRED_NOT_CONFIGURED",
                })
        groups.append({
            "cluster": index,
            "decision": "REVIEW_REQUIRED",
            "reason": "Similarity clustering is a discovery signal, not proof of identical search intent or legal substance.",
            "provisional_primary_id": primary_id,
            "provisional_primary_title": primary.get("title", ""),
            "provisional_primary_url": primary_url,
            "members": members,
        })

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_file = BACKUP / f"blogger-candidate-posts-{stamp}.json"
    backup_payload = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "blog_url": BLOG_URL,
        "blog_id": bid,
        "backup_scope": "All full Blogger API payloads for posts in near-duplicate candidate clusters.",
        "posts": [by_id[x] for x in sorted(backup_ids) if x in by_id],
    }
    backup_file.write_text(json.dumps(backup_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    plan = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "blog_url": BLOG_URL,
        "blog_id": bid,
        "articles_scanned": report["articles_scanned"],
        "candidate_cluster_count": len(groups),
        "backup_file": str(backup_file),
        "mode": "READ_ONLY_DRY_RUN",
        "automatic_changes": False,
        "groups": groups,
        "required_before_apply": [
            "Review whether each group shares the same Egyptian legal search intent.",
            "Review and write the final consolidated article; do not concatenate posts blindly.",
            "Check Search Console performance and inbound links before selecting the permanent primary URL.",
            "Approve every source-to-target redirect individually.",
            "Configure Blogger Custom redirects in Settings; Blogger API v3 does not expose a documented custom-redirect management endpoint.",
        ],
    }
    (OUT / "consolidation-plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (OUT / "redirect-review.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        fields = ["cluster", "source_id", "source_url", "source_path", "target_id", "target_url", "target_path", "status"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(redirects)

    summary = {
        "articles_scanned": report["articles_scanned"],
        "candidate_clusters": len(groups),
        "candidate_posts_backed_up": len(backup_ids),
        "redirects_prepared_for_review": len(redirects),
        "backup_file": str(backup_file),
        "mode": "READ_ONLY_DRY_RUN",
        "blogger_posts_modified": 0,
        "blogger_posts_deleted": 0,
        "redirects_configured": 0,
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
