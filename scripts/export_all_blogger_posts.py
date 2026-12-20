from __future__ import annotations

import json
from pathlib import Path

from blogger_publisher import DEFAULT_BLOG_URL, blog_id, service
from blogger_similarity_audit import BLOGGER_URL, list_all_live_posts, prepare_post

OUTPUT_DIR = Path("artifacts/blogger-archive-audit")


def main() -> int:
    svc = service()
    bid = __import__("os").getenv("BLOGGER_BLOG_ID", "").strip() or blog_id(svc, BLOGGER_URL or DEFAULT_BLOG_URL)
    posts = list_all_live_posts(svc, bid)
    corpus = []
    for post in posts:
        item = prepare_post(post)
        corpus.append({
            "id": str(item.get("id", "")),
            "title": str(item.get("title", "")),
            "url": str(item.get("url", "")),
            "content_html": str(item.get("content", "")),
            "labels": list(item.get("labels", []) or []),
            "published": str(item.get("published", "")),
            "updated": str(item.get("updated", "")),
            "quality_score": item["_quality"],
            "word_count": item["_word_count"],
            "internal_links": item["content"].count("askmahmoudkhyrat.blogspot.com"),
        })
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "full_live_corpus.json"
    path.write_text(json.dumps(corpus, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"FULL_LIVE_CORPUS_EXPORTED={len(corpus)}")
    print("LIVE_POST_MUTATIONS=0")
    print(f"OUTPUT={path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
