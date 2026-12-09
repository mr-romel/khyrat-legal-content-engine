from __future__ import annotations

import csv
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sheets import _ensure_sheet, _execute_with_retry, create_service, get_values, row_to_dict

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "data" / "facebook_groups_directory.csv"
OUT = ROOT / "generated" / "facebook_group_distribution"
CAIRO = ZoneInfo("Africa/Cairo")


def yes(value: str) -> bool:
    return str(value or "").strip().casefold() in {"yes", "y", "true", "1", "نعم", "اه"}


def parse_day(value: str) -> date | None:
    value = str(value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(value[:10], fmt).date()
        except ValueError:
            pass
    return None


def clean_copy(value: str) -> str:
    value = re.sub(r"https?://\S+", "", str(value or ""), flags=re.I)
    value = re.sub(r"(?m)^\s*#\w+\s*", "", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def group_opening(group: dict[str, str]) -> str:
    category = str(group.get("category", "")).strip().casefold()
    area = str(group.get("area", "")).strip()
    if category == "local" and area:
        return f"لأهالي {area}: معلومة قانونية عملية ممكن تفرق في موقف يومي."
    if category == "legal":
        return "نقطة قانونية للنقاش المهني: العبرة دائمًا بتفاصيل الواقعة والنص المنطبق."
    if category == "business":
        return "لأصحاب الأعمال: إجراء بسيط موثق من البداية قد يقلل نزاعًا لاحقًا."
    if category == "employment":
        return "للعاملين وأصحاب الأعمال: قبل اتخاذ أي خطوة، راجع المستند والميعاد والإجراء."
    return "معلومة قانونية عامة من واقع الأسئلة المتكررة في المجتمع."


def build_group_copy(group: dict[str, str], base_text: str, source_url: str) -> str:
    body = clean_copy(base_text)
    opening = group_opening(group)
    if len(body) > 1800:
        body = body[:1790].rsplit(" ", 1)[0].rstrip(" ،؛:") + "…"
    parts = [opening, body]
    if source_url and yes(group.get("allow_external_links", "YES")):
        parts.append("للاطلاع على الشرح الكامل: " + source_url)
    parts.append("المحتوى للتوعية القانونية العامة، والتقييم الدقيق يتطلب مراجعة المستندات والوقائع.")
    return "\n\n".join(part for part in parts if part)


GROUP_HEADERS = [
    "slot", "group_name", "group_url", "area", "category", "topic_tags",
    "rules", "allow_external_links", "post_as", "priority", "min_gap_days",
    "last_posted_at", "active", "notes",
]


def load_groups(path: Path = DIRECTORY) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"Group directory not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_groups_from_sheet(service, spreadsheet_id: str) -> list[dict[str, str]]:
    # The user maintains the 100-group directory in Google Sheets, not in source code.
    _ensure_sheet(service, spreadsheet_id, "FacebookGroups", GROUP_HEADERS)
    values = get_values(service, spreadsheet_id, "FacebookGroups!A1:N101")
    if len(values) <= 1:
        seed_rows = []
        for index in range(1, 101):
            seed_rows.append([
                str(index).zfill(3), "", "", "", "", "", "",
                "YES", "PROFILE", "5", "7", "", "NO", "",
            ])
        _execute_with_retry(
            lambda: service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range="FacebookGroups!A2:N101",
                valueInputOption="RAW",
                body={"values": seed_rows},
            ),
            "seeding 100 Facebook group directory slots",
        )
        values = get_values(service, spreadsheet_id, "FacebookGroups!A1:N101")
    headers = [str(value or "").strip() for value in values[0]]
    return [row_to_dict(row, headers) for row in values[1:] if any(str(value or "").strip() for value in row)]


def load_latest_published_copy(service, spreadsheet_id: str) -> tuple[str, str, str]:
    sheet_range = os.getenv("GOOGLE_SHEET_RANGE", "Content!A:CB")
    values = get_values(service, spreadsheet_id, sheet_range)
    if len(values) < 2:
        raise RuntimeError("Content sheet has no published rows.")
    headers = [str(x or "").strip() for x in values[0]]
    rows = [row_to_dict(row, headers) for row in values[1:]]
    eligible = [
        row for row in rows
        if str(row.get("Facebook Status", "")).strip().upper() == "PUBLISHED"
        and str(row.get("المحتوى", "")).strip()
    ]
    if not eligible:
        raise RuntimeError("No Facebook-published source copy is available.")
    eligible.sort(key=lambda row: (parse_day(row.get("تاريخ النشر", "")) or date.min, str(row.get("ساعة النشر", ""))))
    selected = eligible[-1]
    text = clean_copy(selected.get("المحتوى", ""))
    url = str(selected.get("Blogger URL", "") or "").strip()
    if not text:
        raise RuntimeError("Latest published Facebook source copy is empty.")
    topic = str(selected.get("الموضوع", "") or selected.get("Blogger Search Title", "")).strip()
    return text, url, topic


def build_queue(groups: list[dict[str, str]], base_text: str, source_url: str, today: date, limit: int = 8, topic: str = "") -> list[dict[str, str]]:
    eligible = []
    for group in groups:
        if not yes(group.get("active", "")):
            continue
        name = str(group.get("group_name", "")).strip()
        url = str(group.get("group_url", "")).strip()
        if not name or not url.startswith("https://www.facebook.com/groups/"):
            continue
        group_tags = [
            tag.strip().casefold()
            for tag in str(group.get("topic_tags", "")).split(",")
            if tag.strip()
        ]
        topic_text = f"{topic} {base_text}".casefold()
        if group_tags and not any(tag in topic_text for tag in group_tags):
            continue
        last_posted = parse_day(group.get("last_posted_at", ""))
        try:
            gap = max(1, int(group.get("min_gap_days", "7") or 7))
        except ValueError:
            gap = 7
        if last_posted and today < last_posted + timedelta(days=gap):
            continue
        try:
            priority = int(group.get("priority", "5") or 5)
        except ValueError:
            priority = 5
        eligible.append((priority, last_posted or date.min, group))
    eligible.sort(key=lambda item: (item[0], item[1], str(item[2].get("group_name", ""))))
    queue = []
    for _, _, group in eligible[:max(1, limit)]:
        allow_link = yes(group.get("allow_external_links", "YES"))
        queue.append({
            "group_name": str(group.get("group_name", "")).strip(),
            "group_url": str(group.get("group_url", "")).strip(),
            "area": str(group.get("area", "")).strip(),
            "category": str(group.get("category", "")).strip(),
            "topic_tags": str(group.get("topic_tags", "")).strip(),
            "post_as": str(group.get("post_as", "PROFILE")).strip().upper(),
            "source_url": source_url if allow_link else "",
            "post_text": build_group_copy(group, base_text, source_url if allow_link else ""),
            "status": "READY_FOR_MANUAL_POST",
            "rules_check": str(group.get("rules", "")).strip(),
            "last_posted_at": str(group.get("last_posted_at", "")).strip(),
        })
    return queue


def main() -> int:
    today = datetime.now(CAIRO).date()
    raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip() or os.getenv("GOOGLE_CREDENTIALS", "").strip()
    spreadsheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if not raw or not spreadsheet_id:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON and GOOGLE_SHEET_ID are required.")
    service = create_service(json.loads(raw))
    try:
        groups = load_groups_from_sheet(service, spreadsheet_id)
        print("FACEBOOK_GROUP_DIRECTORY_SOURCE=Google Sheets tab FacebookGroups")
    except Exception as exc:
        print(f"FACEBOOK_GROUP_DIRECTORY_SHEET_UNAVAILABLE: {exc}; using repository CSV fallback.")
        groups = load_groups()
    base_text, source_url, topic = load_latest_published_copy(service, spreadsheet_id)
    limit = max(1, min(12, int(os.getenv("FACEBOOK_GROUP_DAILY_LIMIT", "8"))))
    queue = build_queue(groups, base_text, source_url, today, limit, topic=topic)
    OUT.mkdir(parents=True, exist_ok=True)
    csv_path = OUT / "daily_queue.csv"
    md_path = OUT / "daily_queue.md"
    fields = ["group_name", "group_url", "area", "category", "topic_tags", "post_as", "source_url", "post_text", "status", "rules_check", "last_posted_at"]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(queue)
    lines = [
        f"# Facebook Group Distribution — {today.isoformat()}",
        "",
        f"- Active configured groups: {sum(1 for g in groups if yes(g.get('active', '')))}",
        f"- Prepared today: {len(queue)} (daily cap: {limit})",
        "- Publication mode: manual final post; no automated group submission.",
        "",
    ]
    for index, item in enumerate(queue, 1):
        lines += [
            f"## {index}. {item['group_name']}",
            f"- Area/category: {item['area']} / {item['category']}",
            f"- Topic tags: {item['topic_tags'] or 'general'}",
            f"- Post as: {item['post_as']}",
            f"- Group: {item['group_url']}",
            f"- External link: {'included' if item['source_url'] else 'omitted by group settings'}",
            f"- Rules to check: {item['rules_check'] or 'Review current group rules before posting.'}",
            "",
            item["post_text"],
            "",
        ]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"FACEBOOK_GROUP_QUEUE_COMPLETE: active_groups={sum(1 for g in groups if yes(g.get('active', '')))}; prepared={len(queue)}; daily_limit={limit}")
    print(f"QUEUE_CSV={csv_path}")
    print(f"QUEUE_MARKDOWN={md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
