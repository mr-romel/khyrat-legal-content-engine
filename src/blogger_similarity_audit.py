from __future__ import annotations

import csv
import difflib
import html
import json
import os
import re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

from blogger_publisher import blog_id, service as blogger_service

BLOGGER_URL = os.getenv("BLOGGER_URL", "https://askmahmoudkhyrat.blogspot.com/")
OUTPUT_DIR = Path(os.getenv("BLOGGER_AUDIT_OUTPUT_DIR", "artifacts/blogger-archive-audit"))
ARABIC_DIACRITICS = re.compile(r"[\u064b-\u065f\u0670ـ]")
WORD_RE = re.compile(r"[\u0600-\u06ffA-Za-z0-9]{2,}")
STOPWORDS = {
    "في", "من", "على", "الى", "إلى", "عن", "مع", "هذا", "هذه", "ذلك", "تلك",
    "الذي", "التي", "هو", "هي", "ما", "هل", "كيف", "متى", "لماذا", "ثم",
    "و", "او", "أو", "لا", "كل", "بين", "بعد", "قبل", "وفق", "طبقا",
    "القانون", "قانون", "المصري", "مصر", "المصرية", "بشأن", "دليل", "شرح",
}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "noscript"}:
            self.skip_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript"} and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data):
        if not self.skip_depth and data.strip():
            self.parts.append(data.strip())


def normalize_arabic(value: str) -> str:
    value = html.unescape(str(value or "")).casefold()
    value = re.sub(r"<[^>]+>", " ", value)
    value = value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}))
    value = ARABIC_DIACRITICS.sub("", value)
    value = re.sub(r"[^\u0600-\u06ffA-Za-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def extract_text(content: str) -> str:
    parser = _TextExtractor()
    parser.feed(html.unescape(str(content or "")))
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def tokens(value: str) -> set[str]:
    return {word for word in WORD_RE.findall(normalize_arabic(value)) if word not in STOPWORDS}


def jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def compare_posts(left: dict, right: dict) -> dict:
    left_title = normalize_arabic(left.get("title", ""))
    right_title = normalize_arabic(right.get("title", ""))
    title_ratio = difflib.SequenceMatcher(None, left_title, right_title).ratio()
    left_title_tokens = left.get("_title_tokens") or tokens(left_title)
    right_title_tokens = right.get("_title_tokens") or tokens(right_title)
    left_body_tokens = left.get("_tokens") or tokens(left.get("_text", ""))
    right_body_tokens = right.get("_tokens") or tokens(right.get("_text", ""))
    title_jaccard = jaccard(left_title_tokens, right_title_tokens)
    body_jaccard = jaccard(left_body_tokens, right_body_tokens)
    # Conservative thresholds: generic legal vocabulary must not connect
    # unrelated intents (e.g. administrative refusal, appointment, and dismissal).
    # A candidate needs strong title+body agreement, or near-identical body text.
    same_topic = (
        (title_ratio >= 0.78 and body_jaccard >= 0.32)
        or (title_jaccard >= 0.68 and body_jaccard >= 0.38)
        or body_jaccard >= 0.82
    )
    reasons = []
    if title_ratio >= 0.78:
        reasons.append("STRONG_TITLE_SIMILARITY")
    if title_jaccard >= 0.68:
        reasons.append("STRONG_TITLE_TERM_OVERLAP")
    if body_jaccard >= 0.82:
        reasons.append("NEAR_DUPLICATE_BODY")
    elif same_topic:
        reasons.append("STRONG_TITLE_AND_BODY_MATCH")
    return {
        "title_ratio": round(title_ratio, 4),
        "title_jaccard": round(title_jaccard, 4),
        "body_jaccard": round(body_jaccard, 4),
        "candidate": same_topic,
        "reasons": "|".join(reasons),
    }


def quality_score(post: dict) -> float:
    text = post.get("_text", "")
    word_count = len(WORD_RE.findall(text))
    content = str(post.get("content", "") or "")
    internal_links = len(re.findall(r'href=["\']https?://askmahmoudkhyrat\.blogspot\.com', content, re.I))
    external_links = len(re.findall(r'href=["\']https?://', content, re.I)) - internal_links
    headings = len(re.findall(r"<h[2-4]\b", content, re.I))
    faq = 1 if re.search(r"اسئله شائعه|أسئلة شائعة|الأسئلة الشائعة", text) else 0
    score = min(word_count / 45, 35) + min(internal_links * 2, 12)
    score += min(max(external_links, 0) * 3, 18) + min(headings * 1.5, 12) + faq * 5
    return round(score, 2)


def prepare_post(post: dict) -> dict:
    item = dict(post)
    item["_text"] = extract_text(str(post.get("content", "") or ""))
    item["_tokens"] = tokens(item["_text"])
    item["_title_tokens"] = tokens(str(post.get("title", "") or ""))
    item["_quality"] = quality_score(item)
    item["_word_count"] = len(WORD_RE.findall(item["_text"]))
    return item


def cluster_posts(posts: list[dict]) -> tuple[list[list[int]], list[dict]]:
    prepared = [prepare_post(post) for post in posts]
    pairs = []
    candidate_keys: set[tuple[int, int]] = set()
    for left_index in range(len(prepared)):
        for right_index in range(left_index + 1, len(prepared)):
            result = compare_posts(prepared[left_index], prepared[right_index])
            if result["candidate"]:
                candidate_keys.add((left_index, right_index))
                pairs.append({
                    "left_index": left_index,
                    "right_index": right_index,
                    **result,
                })

    # Complete-link agglomeration prevents transitive chaining: every pair
    # inside a proposed cluster must independently pass the similarity gate.
    clusters = [{index} for index in range(len(prepared))]
    pairs.sort(
        key=lambda pair: (
            max(pair["title_ratio"], pair["title_jaccard"], pair["body_jaccard"]),
            pair["body_jaccard"],
        ),
        reverse=True,
    )
    for pair in pairs:
        left_index, right_index = pair["left_index"], pair["right_index"]
        left_cluster = next((i for i, group in enumerate(clusters) if left_index in group), None)
        right_cluster = next((i for i, group in enumerate(clusters) if right_index in group), None)
        if left_cluster is None or right_cluster is None or left_cluster == right_cluster:
            continue
        left_members, right_members = clusters[left_cluster], clusters[right_cluster]
        if all(
            (min(a, b), max(a, b)) in candidate_keys
            for a in left_members for b in right_members
        ):
            clusters[left_cluster] = left_members | right_members
            clusters.pop(right_cluster)
    result_clusters = [sorted(group) for group in clusters if len(group) > 1]
    result_clusters.sort(key=lambda members: (-len(members), members[0]))
    return result_clusters, pairs


def list_all_live_posts(service, blog_id_value: str) -> list[dict]:
    posts = []
    page_token = None
    while True:
        kwargs = {"blogId": blog_id_value, "status": ["LIVE"], "fetchBodies": True, "maxResults": 500}
        if page_token:
            kwargs["pageToken"] = page_token
        response = service.posts().list(**kwargs).execute()
        posts.extend(response.get("items", []) or [])
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return posts


def write_report(posts: list[dict], clusters: list[list[int]], pairs: list[dict]) -> dict:
    prepared = [prepare_post(post) for post in posts]
    cluster_rows = []
    for cluster_number, members in enumerate(clusters, start=1):
        ranked = sorted(members, key=lambda index: (prepared[index]["_quality"], prepared[index]["_word_count"], str(prepared[index].get("updated", ""))), reverse=True)
        suggested_index = ranked[0]
        for index in ranked:
            post = prepared[index]
            cluster_rows.append({
                "cluster_id": cluster_number,
                "suggested_canonical": "YES" if index == suggested_index else "NO",
                "quality_score": post["_quality"],
                "word_count": post["_word_count"],
                "internal_links": len(re.findall(r'href=["\']https?://askmahmoudkhyrat\.blogspot\.com', str(post.get("content", "")), re.I)),
                "post_id": str(post.get("id", "")),
                "title": str(post.get("title", "")),
                "url": str(post.get("url", "")),
                "published": str(post.get("published", "")),
                "updated": str(post.get("updated", "")),
            })
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cluster_path = OUTPUT_DIR / "similarity_clusters.csv"
    with cluster_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(cluster_rows[0]) if cluster_rows else [
            "cluster_id", "suggested_canonical", "quality_score", "word_count",
            "internal_links", "post_id", "title", "url", "published", "updated",
        ])
        writer.writeheader()
        writer.writerows(cluster_rows)

    pair_rows = []
    for pair in pairs:
        left, right = prepared[pair["left_index"]], prepared[pair["right_index"]]
        pair_rows.append({
            "left_title": left.get("title", ""),
            "left_url": left.get("url", ""),
            "right_title": right.get("title", ""),
            "right_url": right.get("url", ""),
            "title_ratio": pair["title_ratio"],
            "title_jaccard": pair["title_jaccard"],
            "body_jaccard": pair["body_jaccard"],
            "reasons": pair["reasons"],
        })
    pair_path = OUTPUT_DIR / "similarity_pairs.csv"
    with pair_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(pair_rows[0]) if pair_rows else [
            "left_title", "left_url", "right_title", "right_url",
            "title_ratio", "title_jaccard", "body_jaccard", "reasons",
        ])
        writer.writeheader()
        writer.writerows(pair_rows)

    # Export the full source material and existing Blogger labels so the
    # editorial consolidation stage can compare actual legal substance,
    # preserve unique sections, and select a canonical using Search Console.
    # This report is read-only and does not mutate any live Blogger post.
    editorial_clusters = []
    for cluster_number, members in enumerate(clusters, start=1):
        ranked = sorted(
            members,
            key=lambda index: (
                prepared[index]["_quality"],
                prepared[index]["_word_count"],
                str(prepared[index].get("updated", "")),
            ),
            reverse=True,
        )
        editorial_clusters.append({
            "cluster_id": cluster_number,
            "provisional_candidate_post_id": str(prepared[ranked[0]].get("id", "")),
            "candidate_is_not_final_canonical": True,
            "posts": [
                {
                    "id": str(prepared[index].get("id", "")),
                    "title": str(prepared[index].get("title", "")),
                    "url": str(prepared[index].get("url", "")),
                    "content_html": str(prepared[index].get("content", "")),
                    "labels": list(prepared[index].get("labels", []) or []),
                    "published": str(prepared[index].get("published", "")),
                    "updated": str(prepared[index].get("updated", "")),
                    "quality_score": prepared[index]["_quality"],
                    "word_count": prepared[index]["_word_count"],
                    "internal_links": len(re.findall(
                        r"""href=["']https?://askmahmoudkhyrat\.blogspot\.com""",
                        str(prepared[index].get("content", "")), re.I
                    )),
                }
                for index in ranked
            ],
        })
    editorial_path = OUTPUT_DIR / "editorial_consolidation_source.json"
    editorial_path.write_text(
        json.dumps(editorial_clusters, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Export every live post, including posts that did not enter a title/body
    # similarity cluster. Semantic consolidation must inspect all live URLs;
    # otherwise different-title pages with the same search intent are missed.
    all_live_path = OUTPUT_DIR / "all_live_posts.json"
    all_live_posts = [
        {
            "id": str(post.get("id", "")),
            "title": str(post.get("title", "")),
            "url": str(post.get("url", "")),
            "content_html": str(post.get("content", "")),
            "labels": list(post.get("labels", []) or []),
            "published": str(post.get("published", "")),
            "updated": str(post.get("updated", "")),
            "quality_score": prepared[index]["_quality"],
            "word_count": prepared[index]["_word_count"],
            "internal_links": len(re.findall(
                r"""href=["']https?://askmahmoudkhyrat\.blogspot\.com""",
                str(post.get("content", "")), re.I
            )),
        }
        for index, post in enumerate(posts)
    ]
    all_live_path.write_text(
        json.dumps(all_live_posts, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    summary = {
        "live_posts_scanned": len(posts),
        "candidate_pairs": len(pairs),
        "similarity_clusters": len(clusters),
        "posts_in_clusters": sum(len(cluster) for cluster in clusters),
        "draft_actions_taken": 0,
        "live_post_mutations": 0,
        "canonical_selection": "provisional quality heuristic only; final choice requires Search Console performance and legal-intent review",
        "files": [str(cluster_path), str(pair_path), str(editorial_path), str(all_live_path)],
    }
    (OUTPUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    service = blogger_service()
    blog_id_value = os.getenv("BLOGGER_BLOG_ID", "").strip() or blog_id(service, BLOGGER_URL)
    posts = list_all_live_posts(service, blog_id_value)
    clusters, pairs = cluster_posts(posts)
    summary = write_report(posts, clusters, pairs)
    print("BLOGGER_ARCHIVE_SIMILARITY_AUDIT: " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
