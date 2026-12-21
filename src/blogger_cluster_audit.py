from __future__ import annotations

import csv
import html
import json
import os
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from html.parser import HTMLParser

from blogger_publisher import DEFAULT_BLOG_URL, _clean, _list_blogger_posts, blog_id, service

OUT = Path("artifacts/blogger-content-audit")
STOP = {
    "في", "من", "على", "عن", "الى", "إلى", "ما", "ماذا", "هل", "كيف", "متى",
    "هذا", "هذه", "ذلك", "تلك", "الذي", "التي", "مع", "بعد", "قبل", "كل",
    "بين", "عند", "كان", "تكون", "يكون", "يمكن", "قد", "او", "أو", "و",
    "القانون", "قانون", "المصري", "المصرية", "مصر", "شرح", "دليل", "اعرف",
    "تعرف", "حقوق", "حق", "اهم", "أهم", "تفاصيل", "كل", "حول",
}


def normalize(value: str) -> str:
    text = html.unescape(str(value or "")).casefold()
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[إأآٱ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    text = re.sub(r"[^\w\u0600-\u06ff ]+", " ", text)
    return " ".join(text.split())


def tokens(value: str) -> set[str]:
    return {w for w in normalize(value).split() if len(w) > 2 and w not in STOP}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a or b else 0.0


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.in_script = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.in_script += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.in_script:
            self.in_script -= 1

    def handle_data(self, data):
        if not self.in_script and data.strip():
            self.parts.append(data.strip())


def visible_text(content: str) -> str:
    parser = TextExtractor()
    try:
        parser.feed(str(content or ""))
        return " ".join(parser.parts)
    except Exception:
        return normalize(content)


def article_record(item: dict[str, Any]) -> dict[str, Any]:
    title = _clean(item.get("title"))
    content = str(item.get("content") or "")
    text = visible_text(content)
    labels = item.get("labels") or []
    if not isinstance(labels, list):
        labels = []
    return {
        "id": _clean(item.get("id")),
        "title": title,
        "url": _clean(item.get("url")),
        "status": _clean(item.get("status")),
        "published": _clean(item.get("published")),
        "updated": _clean(item.get("updated")),
        "labels": labels,
        "content_chars": len(text),
        "text": text,
        "title_tokens": tokens(title),
        "body_tokens": tokens(text[:5000]),
        "canonical_present_in_content": bool(re.search(r"""<link\b[^>]*\brel\s*=\s*(['"])canonical\1""", content, re.I)),
        "meta_description_present_in_content": bool(re.search(r"""<meta\b[^>]*\bname\s*=\s*(['"])description\1""", content, re.I)),
        "h1_count": len(re.findall(r"<h1\b", content, re.I)),
        "h2_count": len(re.findall(r"<h2\b", content, re.I)),
    }


def similarity(a: dict[str, Any], b: dict[str, Any]) -> tuple[float, float, float]:
    title_j = jaccard(a["title_tokens"], b["title_tokens"])
    title_seq = SequenceMatcher(None, normalize(a["title"]), normalize(b["title"])).ratio()
    body_j = jaccard(a["body_tokens"], b["body_tokens"])
    title_score = 0.65 * title_j + 0.35 * title_seq
    combined = 0.65 * title_score + 0.35 * body_j
    return title_score, body_j, combined


def choose_candidate_primary(records: list[dict[str, Any]]) -> dict[str, Any]:
    # This is a structural recommendation only. Search performance must be joined
    # from Search Console before a canonical/redirect decision is approved.
    return max(records, key=lambda x: (
        x["status"].upper() == "LIVE",
        bool(x["url"]),
        x["content_chars"],
        x["published"],
    ))


def build_report(items: list[dict[str, Any]], blog_url: str = DEFAULT_BLOG_URL) -> dict[str, Any]:
    records = [article_record(x) for x in items if _clean(x.get("id")) and _clean(x.get("title"))]
    parent = list(range(len(records)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pairs = []
    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            ts, bs, score = similarity(records[i], records[j])
            # Conservative discovery threshold: candidates only, never auto-merge.
            if ts >= 0.56 or (ts >= 0.38 and score >= 0.43 and bs >= 0.25):
                union(i, j)
                pairs.append({
                    "article_a": records[i]["id"], "title_a": records[i]["title"],
                    "url_a": records[i]["url"], "article_b": records[j]["id"],
                    "title_b": records[j]["title"], "url_b": records[j]["url"],
                    "title_similarity": round(ts, 4), "body_similarity": round(bs, 4),
                    "combined_similarity": round(score, 4),
                    "decision": "REVIEW_SEARCH_INTENT_AND_GSC_BEFORE_MERGE",
                })

    groups = defaultdict(list)
    for i, record in enumerate(records):
        groups[find(i)].append(record)

    clusters = []
    for members in groups.values():
        if len(members) < 2:
            continue
        primary = choose_candidate_primary(members)
        clusters.append({
            "cluster_size": len(members),
            "provisional_primary_id": primary["id"],
            "provisional_primary_title": primary["title"],
            "provisional_primary_url": primary["url"],
            "primary_rule": "LIVE status, then URL, then content length; not a traffic-based decision",
            "members": [{
                "id": x["id"], "title": x["title"], "url": x["url"],
                "status": x["status"], "published": x["published"],
                "labels": x["labels"], "content_chars": x["content_chars"],
                "canonical_present_in_content": x["canonical_present_in_content"],
                "meta_description_present_in_content": x["meta_description_present_in_content"],
                "h1_count": x["h1_count"], "h2_count": x["h2_count"],
            } for x in sorted(members, key=lambda x: (x["published"], x["title"]))],
        })

    exact = defaultdict(list)
    for x in records:
        key = (normalize(x["title"]), normalize(x["text"]))
        exact[key].append(x)
    exact_groups = [
        [{"id": x["id"], "title": x["title"], "url": x["url"], "status": x["status"]} for x in group]
        for group in exact.values() if len(group) > 1
    ]

    seo = [{
        "id": x["id"], "title": x["title"], "url": x["url"], "status": x["status"],
        "content_chars": x["content_chars"], "labels": x["labels"],
        "canonical_present_in_content": x["canonical_present_in_content"],
        "meta_description_present_in_content": x["meta_description_present_in_content"],
        "h1_count": x["h1_count"], "h2_count": x["h2_count"],
    } for x in records]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "blog_url": blog_url,
        "articles_scanned": len(records),
        "exact_duplicate_groups": exact_groups,
        "near_duplicate_clusters": clusters,
        "similarity_pairs": sorted(pairs, key=lambda x: x["combined_similarity"], reverse=True),
        "seo_structure_audit": seo,
        "safety": {
            "read_only": True,
            "no_posts_deleted_or_edited": True,
            "no_canonical_or_redirect_changes": True,
            "cluster_primary_is_provisional": True,
            "required_before_merge": [
                "Compare search intent and Egyptian legal jurisdiction.",
                "Join Search Console clicks, impressions, CTR and position for each URL.",
                "Preserve the strongest URL and map redirects only after explicit review.",
            ],
        },
    }


def main() -> int:
    blog_url = os.getenv("BLOGGER_URL", DEFAULT_BLOG_URL).strip() or DEFAULT_BLOG_URL
    svc = service()
    bid = blog_id(svc, blog_url)
    items = _list_blogger_posts(svc, bid)
    report = build_report(items, blog_url=blog_url)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (OUT / "clusters.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "cluster_size", "provisional_primary_id", "provisional_primary_title",
            "provisional_primary_url", "member_id", "member_title", "member_url",
            "member_status", "published", "content_chars",
        ])
        writer.writeheader()
        for cluster in report["near_duplicate_clusters"]:
            for member in cluster["members"]:
                writer.writerow({
                    "cluster_size": cluster["cluster_size"],
                    "provisional_primary_id": cluster["provisional_primary_id"],
                    "provisional_primary_title": cluster["provisional_primary_title"],
                    "provisional_primary_url": cluster["provisional_primary_url"],
                    "member_id": member["id"], "member_title": member["title"],
                    "member_url": member["url"], "member_status": member["status"],
                    "published": member["published"], "content_chars": member["content_chars"],
                })
    print(json.dumps({
        "articles_scanned": report["articles_scanned"],
        "exact_duplicate_groups": len(report["exact_duplicate_groups"]),
        "near_duplicate_clusters": len(report["near_duplicate_clusters"]),
        "candidate_pairs": len(report["similarity_pairs"]),
        "output": str(OUT),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
