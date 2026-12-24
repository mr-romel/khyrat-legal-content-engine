from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from config import _complete_queue_range, _service_account_info, _sheet_id
from sheets import create_service, get_values, row_to_dict
from post_bank import BANK_HEADERS
from utils import sheet_name_from_range

OUT = Path("artifacts/social-duplicate-audit")
STOPWORDS = {
    "القانون", "قانون", "المصري", "المصرية", "مصر", "في", "من", "على", "عن",
    "ما", "هل", "كيف", "متى", "لماذا", "دليل", "عملي", "عملية", "شرح",
    "شروط", "ضوابط", "حالات", "أهم", "اهم", "أساسيات", "اساسيات",
    "إجراءات", "اجراءات", "كيفية", "قبل", "بعد", "مع", "بين", "كل",
}


def normalize_body(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"https?://\S+", " ", text, flags=re.I)
    text = re.sub(r"#[\w\u0600-\u06FF_]+", " ", text)
    text = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", text)
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text, flags=re.UNICODE)
    return " ".join(text.casefold().split())


def topic_tokens(value: str) -> set[str]:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", text)
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text, flags=re.UNICODE)
    result = set()
    for token in text.split():
        if token.startswith("ال") and len(token) > 4:
            token = token[2:]
        if len(token) > 1 and token not in STOPWORDS:
            result.add(token)
    return result


def is_published(row: dict[str, str]) -> bool:
    status = str(row.get("الحالة", "") or "").strip().upper()
    fb = str(row.get("Facebook Status", "") or "").strip().upper()
    li = str(row.get("LinkedIn Status", "") or "").strip().upper()
    return (
        status in {"PUBLISHED", "PARTIAL_FAILED", "PARTIAL"}
        or fb == "PUBLISHED" or li == "PUBLISHED"
        or bool(str(row.get("Facebook Post ID", "") or "").strip())
        or bool(str(row.get("LinkedIn Post ID", "") or "").strip())
    )


def compact_row(number: int, row: dict[str, str]) -> dict:
    return {
        "row": number,
        "source_id": str(row.get("ID", "") or "").strip(),
        "topic": str(row.get("الموضوع", "") or "").strip(),
        "status": str(row.get("الحالة", "") or "").strip(),
        "facebook_status": str(row.get("Facebook Status", "") or "").strip(),
        "facebook_post_id": str(row.get("Facebook Post ID", "") or "").strip(),
        "linkedin_status": str(row.get("LinkedIn Status", "") or "").strip(),
        "linkedin_post_id": str(row.get("LinkedIn Post ID", "") or "").strip(),
        "content_chars": len(str(row.get("المحتوى", "") or "")),
    }


def main() -> int:
    # This audit needs only Google Sheets read access. Do not load unrelated
    # Facebook, LinkedIn, Cloudflare, or Gemini publishing credentials.
    service = create_service(_service_account_info())
    spreadsheet_id = _sheet_id()
    sheet_range = _complete_queue_range()
    sheet_name = sheet_name_from_range(sheet_range)
    values = get_values(service, spreadsheet_id, f"{sheet_name}!A:BZ")
    if not values or not values[0]:
        raise RuntimeError("Social duplicate audit could not read the Content header row.")
    headers = [str(value or "").strip() for value in values[0]]
    rows = [(number, row_to_dict(raw, headers)) for number, raw in enumerate(values[1:], start=2)]
    # Read PostBank directly. Do not call get_bank_rows(), because its helper
    # also ensures/creates the tab and rewrites headers, which would violate
    # this audit's read-only contract.
    try:
        bank_values = get_values(service, spreadsheet_id, "PostBank!A:N")
        bank_rows = []
        for raw in bank_values[1:]:
            padded = list(raw) + [""] * (len(BANK_HEADERS) - len(raw))
            bank_rows.append({BANK_HEADERS[i]: str(padded[i]) for i in range(len(BANK_HEADERS))})
    except Exception:
        bank_rows = []

    by_id = defaultdict(list)
    by_body = defaultdict(list)
    published_rows = []
    for number, row in rows:
        source_id = str(row.get("ID", "") or "").strip()
        body_key = normalize_body(str(row.get("المحتوى", "") or ""))
        if source_id:
            by_id[source_id].append((number, row))
        if len(body_key) >= 160:
            by_body[hashlib.sha256(body_key.encode("utf-8")).hexdigest()].append((number, row))
        if is_published(row):
            published_rows.append((number, row))

    duplicate_ids = []
    for source_id, entries in by_id.items():
        if len(entries) > 1:
            duplicate_ids.append({
                "source_id": source_id,
                "rows": [compact_row(number, row) for number, row in entries],
            })

    exact_content = []
    for digest, entries in by_body.items():
        if len(entries) < 2:
            continue
        exact_content.append({
            "content_sha256": digest,
            "rows": [compact_row(number, row) for number, row in entries],
            "published_count": sum(1 for _, row in entries if is_published(row)),
        })

    near_topics = []
    published_topics = [
        (number, row, topic_tokens(str(row.get("الموضوع", "") or "")))
        for number, row in published_rows
        if str(row.get("الموضوع", "") or "").strip()
    ]
    seen_pairs = set()
    for index, (left_number, left_row, left_tokens) in enumerate(published_topics):
        if len(left_tokens) < 2:
            continue
        for right_number, right_row, right_tokens in published_topics[index + 1:]:
            if len(right_tokens) < 2:
                continue
            overlap = len(left_tokens & right_tokens)
            if overlap < 2:
                continue
            containment = overlap / min(len(left_tokens), len(right_tokens))
            jaccard = overlap / len(left_tokens | right_tokens)
            if containment >= 0.90 or jaccard >= 0.72:
                pair = (left_number, right_number)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                near_topics.append({
                    "similarity": round(jaccard, 3),
                    "shared_terms": sorted(left_tokens & right_tokens),
                    "left": compact_row(left_number, left_row),
                    "right": compact_row(right_number, right_row),
                })

    bank_by_source = defaultdict(list)
    bank_by_body = defaultdict(list)
    for entry in bank_rows:
        source_id = str(entry.get("Source Row ID", "") or "").strip()
        body_key = normalize_body(str(entry.get("المحتوى", "") or ""))
        if source_id:
            bank_by_source[source_id].append(entry)
        if len(body_key) >= 160:
            bank_by_body[hashlib.sha256(body_key.encode("utf-8")).hexdigest()].append(entry)
    bank_source_duplicates = [
        {"source_id": key, "count": len(entries)}
        for key, entries in bank_by_source.items() if len(entries) > 1
    ]
    bank_body_duplicates = [
        {"content_sha256": key, "count": len(entries),
         "topics": [str(entry.get("الموضوع", "") or "") for entry in entries]}
        for key, entries in bank_by_body.items() if len(entries) > 1
    ]

    OUT.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sheet": sheet_name,
        "rows_scanned": len(rows),
        "published_or_partial_rows": len(published_rows),
        "postbank_rows": len(bank_rows),
        "duplicate_source_id_groups": duplicate_ids,
        "exact_content_duplicate_groups": exact_content,
        "near_duplicate_published_topic_pairs": near_topics,
        "postbank_duplicate_source_ids": bank_source_duplicates,
        "postbank_exact_content_duplicates": bank_body_duplicates,
        "safety": "READ_ONLY_NO_SHEET_OR_SOCIAL_CHANGES",
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (OUT / "near-duplicate-topics.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        fields = ["similarity", "shared_terms", "left_row", "left_source_id", "left_topic",
                  "right_row", "right_source_id", "right_topic", "left_facebook", "right_facebook",
                  "left_linkedin", "right_linkedin"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in near_topics:
            left, right = item["left"], item["right"]
            writer.writerow({
                "similarity": item["similarity"], "shared_terms": " | ".join(item["shared_terms"]),
                "left_row": left["row"], "left_source_id": left["source_id"], "left_topic": left["topic"],
                "right_row": right["row"], "right_source_id": right["source_id"], "right_topic": right["topic"],
                "left_facebook": left["facebook_status"], "right_facebook": right["facebook_status"],
                "left_linkedin": left["linkedin_status"], "right_linkedin": right["linkedin_status"],
            })
    summary = {
        "rows_scanned": len(rows),
        "published_or_partial_rows": len(published_rows),
        "duplicate_source_id_groups": len(duplicate_ids),
        "exact_content_duplicate_groups": len(exact_content),
        "near_duplicate_published_topic_pairs": len(near_topics),
        "postbank_exact_content_duplicate_groups": len(bank_body_duplicates),
        "mode": "READ_ONLY",
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
