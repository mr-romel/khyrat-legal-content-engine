from __future__ import annotations

import csv
import json
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any

from blogger_search_console_prioritizer import prioritize
from blogger_seo_audit import run as run_public_audit
from config import _service_account_info, _sheet_id
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

BLOG_URL = "https://askmahmoudkhyrat.blogspot.com/"
CAIRO = ZoneInfo("Africa/Cairo")
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]


def _gsc_service():
    info = _service_account_info()
    credentials = Credentials.from_service_account_info(info, scopes=SCOPES)
    return build("searchconsole", "v1", credentials=credentials, cache_discovery=False)


def _query(service, site: str, start: str, end: str, dimensions: list[str]) -> list[dict[str, Any]]:
    # Search Analytics caps each request at 25,000 rows; paginate to retain
    # additional query/page combinations rather than silently dropping them.
    raw_rows: list[dict[str, Any]] = []
    page_size = 25000
    max_rows = max(page_size, min(100000, int(os.getenv("SEARCH_CONSOLE_MAX_ROWS", "100000"))))
    for start_row in range(0, max_rows, page_size):
        response = service.searchanalytics().query(
            siteUrl=site,
            body={
                "startDate": start,
                "endDate": end,
                "dimensions": dimensions,
                "rowLimit": page_size,
                "startRow": start_row,
                "dataState": "final",
            },
        ).execute()
        batch = response.get("rows", []) or []
        raw_rows.extend(batch)
        if len(batch) < page_size:
            break
    result = []
    for row in raw_rows:
        keys = row.get("keys", [])
        item = {
            "clicks": float(row.get("clicks", 0) or 0),
            "impressions": float(row.get("impressions", 0) or 0),
            "ctr": float(row.get("ctr", 0) or 0),
            "position": float(row.get("position", 0) or 0),
        }
        for index, dimension in enumerate(dimensions):
            item[dimension] = str(keys[index]) if index < len(keys) else ""
        if "query" in dimensions and "page" in dimensions:
            item["query_page_key"] = f'{item.get("query", "")}||{item.get("page", "")}'
        result.append(item)
    return result


def inspect_index_status(service, site: str, urls: list[str], limit: int = 100) -> list[dict]:
    """Use Search Console URL Inspection API; preserve per-URL failures as unknown."""
    results = []
    for url in list(dict.fromkeys(str(value).strip() for value in urls if str(value).strip()))[:max(1, min(200, limit))]:
        try:
            response = service.urlInspection().index().inspect(
                body={"inspectionUrl": url, "siteUrl": site}
            ).execute()
            status = (response.get("inspectionResult") or {}).get("indexStatusResult") or {}
            results.append({
                "url": url,
                "verdict": status.get("verdict", "UNKNOWN"),
                "coverage_state": status.get("coverageState", ""),
                "indexing_state": status.get("indexingState", ""),
                "robots_txt_state": status.get("robotsTxtState", ""),
                "page_fetch_state": status.get("pageFetchState", ""),
                "last_crawl_time": status.get("lastCrawlTime", ""),
                "google_canonical": status.get("googleCanonical", ""),
                "user_canonical": status.get("userCanonical", ""),
            })
        except Exception as exc:
            results.append({"url": url, "verdict": "UNKNOWN", "error": str(exc)[:500]})
    return results


def select_daily_inspection_urls(urls: list[str], limit: int, day_ordinal: int) -> list[str]:
    """Select a deterministic rotating slice; no URL repeats within a batch."""
    unique = list(dict.fromkeys(str(value).strip() for value in urls if str(value).strip()))
    bounded = max(1, min(200, int(limit)))
    if len(unique) <= bounded:
        return unique
    offset = (int(day_ordinal) * bounded) % len(unique)
    return (unique[offset:] + unique[:offset])[:bounded]


def classify_indexing_action(row: dict) -> str:
    """Translate Google URL Inspection states into conservative, actionable next steps."""
    coverage = str(row.get("coverage_state", "") or "").casefold()
    verdict = str(row.get("verdict", "") or "").upper()
    if row.get("error") or verdict == "UNKNOWN":
        return "RECHECK_INSPECTION_API"
    if verdict == "PASS":
        return "MONITOR_PERFORMANCE"
    if "discovered - currently not indexed" in coverage:
        return "IMPROVE_DISCOVERY_AND_CONTEXTUAL_LINKS"
    if "crawled - currently not indexed" in coverage:
        return "REVIEW_UNIQUENESS_AND_CONTENT_VALUE"
    if "duplicate" in coverage or "alternate page" in coverage:
        return "REVIEW_CANONICAL_AND_DUPLICATION"
    if "blocked by robots" in coverage or "blocked due to access" in coverage:
        return "FIX_CRAWL_ACCESS"
    if "soft 404" in coverage or "not found" in coverage:
        return "VERIFY_URL_AND_CONTENT_STATUS"
    if verdict == "FAIL":
        return "INVESTIGATE_INDEXING_EXCLUSION"
    return "INSPECT_COVERAGE_DETAILS"


def _totals(rows: list[dict]) -> dict[str, float]:
    clicks = sum(float(row.get("clicks", 0) or 0) for row in rows)
    impressions = sum(float(row.get("impressions", 0) or 0) for row in rows)
    return {
        "clicks": round(clicks, 2),
        "impressions": round(impressions, 2),
        "ctr": round(clicks / impressions, 5) if impressions else 0,
    }


def classify_query_intent(query: str) -> str:
    """Lightweight Arabic query intent; do not assume every legal query is commercial."""
    q = str(query or "").casefold()
    if any(term in q for term in ("سعر", "تكلفة", "أتعاب", "رقم محامي", "مكتب محاماة", "حجز استشارة", "اطلب استشارة")):
        return "COMMERCIAL"
    if any(term in q for term in ("ازاي", "إزاي", "كيف", "خطوات", "إجراءات", "المستندات", "طريقة")):
        return "HOW_TO"
    if any(term in q for term in ("هل", "يجوز", "يحق", "متى", "ما حكم", "ما هي", "ما هو", "لماذا")) or "؟" in q:
        return "QUESTION"
    if any(term in q for term in ("مقارنة", "الفرق بين", "أفضل", "افضل")):
        return "COMPARISON"
    return "INFORMATIONAL"


def ranking_bucket(position: float) -> str:
    if position <= 3:
        return "TOP_3"
    if position <= 10:
        return "PAGE_1"
    if position <= 20:
        return "PAGE_2"
    if position <= 50:
        return "PAGE_3_TO_5"
    return "BEYOND_50"


def build_ranking_opportunity_queue(audit: dict, query_rows: list[dict]) -> list[dict]:
    """Keep all observed query/page rows with impressions, including positions beyond 50."""
    titles = {
        str(post.get("url", "")).split("#", 1)[0].rstrip("/"): str(post.get("title", ""))
        for post in audit.get("posts", []) if post.get("url")
    }
    output = []
    for row in query_rows:
        position = float(row.get("position", 0) or 0)
        impressions = float(row.get("impressions", 0) or 0)
        query = str(row.get("query", "") or "").strip()
        page = str(row.get("page", "") or "")
        if not query or not page or impressions <= 0 or position <= 0:
            continue
        ctr = float(row.get("ctr", 0) or 0)
        bucket = ranking_bucket(position)
        if bucket == "TOP_3" and ctr >= 0.05:
            action = "PROTECT_TOP_RANKING_AND_IMPROVE_CONVERSION"
        elif bucket in {"TOP_3", "PAGE_1"}:
            action = "IMPROVE_SNIPPET_AND_MATCH_SEARCH_INTENT"
        elif bucket == "PAGE_2":
            action = "STRENGTHEN_RELEVANCE_AND_INTERNAL_LINKS"
        elif bucket == "PAGE_3_TO_5":
            action = "REVIEW_CONTENT_GAPS_AND_BUILD_TOPICAL_AUTHORITY"
        else:
            action = "VALIDATE_RELEVANCE_AND_DISCOVERY_BEFORE_CONTENT_EXPANSION"
        output.append({
            **row,
            "article_title": titles.get(page.split("#", 1)[0].rstrip("/"), ""),
            "intent": classify_query_intent(query),
            "ranking_bucket": bucket,
            "recommended_action": action,
            "ctr_percent": round(ctr * 100, 2),
            "optimization_brief": (
                "راجع نية الباحث ومطابقة الصفحة، ثم حسّن العنوان والوصف والإجابة المباشرة والعناوين الفرعية "
                "والروابط الداخلية ذات الصلة. لا تحشو الكلمات ولا تضف ادعاءات قانونية غير موثقة."
            ),
        })
    output.sort(key=lambda item: (
        -float(item.get("impressions", 0)),
        float(item.get("position", 0)),
        -float(item.get("clicks", 0)),
    ))
    return output[:5000]


def build_page_two_queue(audit: dict, query_rows: list[dict]) -> list[dict]:
    """Return observed queries ranking 11–20, joined to their live article title."""
    titles = {
        str(post.get("url", "")).split("#", 1)[0].rstrip("/"): str(post.get("title", ""))
        for post in audit.get("posts", []) if post.get("url")
    }
    output = []
    for row in query_rows:
        position = float(row.get("position", 0) or 0)
        impressions = float(row.get("impressions", 0) or 0)
        if not (11 <= position <= 20 and impressions > 0):
            continue
        page = str(row.get("page", "") or "")
        query = str(row.get("query", "") or "").strip()
        if not query or not page:
            continue
        ctr = float(row.get("ctr", 0) or 0)
        output.append({
            **row,
            "article_title": titles.get(page.split("#", 1)[0].rstrip("/"), ""),
            "intent": classify_query_intent(query),
            "recommended_action": "REVIEW_TITLE_META_AND_H2",
            "optimization_brief": (
                "راجع مطابقة العنوان والوصف لنية الباحث، ثم أضف إجابة مباشرة وعناوين H2 للأسئلة الفرعية "
                "والنقاط التي لا يغطيها المقال؛ لا تنشر تعديلًا قانونيًا دون مراجعة بشرية."
            ),
            "ctr_percent": round(ctr * 100, 2),
        })
    output.sort(key=lambda item: (-float(item.get("impressions", 0)), float(item.get("position", 0))))
    return output[:500]


def build_growth_snapshot(
    audit: dict, page_rows: list[dict], query_rows: list[dict], start: str, end: str,
    index_rows: list[dict] | None = None,
    previous_page_rows: list[dict] | None = None,
    previous_query_rows: list[dict] | None = None,
) -> dict:
    page_metrics = [
        {
            "url": row.get("page", ""),
            "clicks": row.get("clicks", 0),
            "impressions": row.get("impressions", 0),
            "ctr": row.get("ctr", 0),
            "position": row.get("position", 0),
        }
        for row in page_rows if row.get("page")
    ]
    priorities = prioritize(audit, page_metrics, limit=250)
    query_opportunities = []
    for row in query_rows:
        impressions = float(row.get("impressions", 0) or 0)
        ctr = float(row.get("ctr", 0) or 0)
        position = float(row.get("position", 0) or 0)
        if impressions < 1:
            continue
        reasons = []
        if impressions >= 100 and ctr < 0.02:
            reasons.append("LOW_CTR")
        if impressions >= 20 and 4 <= position <= 20:
            reasons.append("STRIKING_DISTANCE")
        if reasons:
            query_opportunities.append({
                **row,
                "ctr_percent": round(ctr * 100, 2),
                "reasons": reasons,
            })
    query_opportunities.sort(
        key=lambda row: (
            -len(row["reasons"]),
            -float(row.get("impressions", 0)),
            float(row.get("position", 0)),
        )
    )
    page_two_keywords = build_page_two_queue(audit, query_rows)
    ranking_opportunities = build_ranking_opportunity_queue(audit, query_rows)
    ranking_bucket_counts = {
        bucket: sum(1 for row in ranking_opportunities if row["ranking_bucket"] == bucket)
        for bucket in ("TOP_3", "PAGE_1", "PAGE_2", "PAGE_3_TO_5", "BEYOND_50")
    }
    totals = _totals(page_rows)
    previous_page_rows = previous_page_rows or []
    previous_query_rows = previous_query_rows or []
    previous_totals = _totals(previous_page_rows)
    index_rows = index_rows or []
    index_rows = [{**row, "recommended_action": classify_indexing_action(row)} for row in index_rows]
    index_summary = {
        "urls_inspected": len(index_rows),
        "indexed_pass": sum(1 for row in index_rows if row.get("verdict") == "PASS"),
        "not_indexed_or_blocked": sum(1 for row in index_rows if row.get("verdict") == "FAIL"),
        "neutral_not_yet_indexed_or_decided": sum(1 for row in index_rows if row.get("verdict") == "NEUTRAL"),
        "unknown_or_api_error": sum(1 for row in index_rows if row.get("verdict") == "UNKNOWN" or bool(row.get("error"))),
        "recommended_actions": {
            action: sum(1 for row in index_rows if row["recommended_action"] == action)
            for action in sorted({row["recommended_action"] for row in index_rows})
        },
        "results": index_rows,
    }
    return {
        "generated_at": datetime.now(CAIRO).isoformat(),
        "site": os.getenv("SEARCH_CONSOLE_SITE_URL", BLOG_URL).strip(),
        "period": {"start": start, "end": end, "data_state": "final"},
        "comparison": {
            "previous_start": (date.fromisoformat(start) - timedelta(days=(date.fromisoformat(end) - date.fromisoformat(start)).days + 1)).isoformat(),
            "previous_end": (date.fromisoformat(start) - timedelta(days=1)).isoformat(),
            "previous_query_rows": len(previous_query_rows),
            "previous_page_rows": len(previous_page_rows),
            "clicks_delta": round(totals["clicks"] - previous_totals["clicks"], 2),
            "impressions_delta": round(totals["impressions"] - previous_totals["impressions"], 2),
            "ctr_delta": round(totals["ctr"] - previous_totals["ctr"], 5),
            "previous_totals": previous_totals,
        },
        "measurement": {
            "pages_with_data": len(page_rows),
            "queries_with_data": len(query_rows),
            "clicks": totals["clicks"],
            "impressions": totals["impressions"],
            "ctr": totals["ctr"],
            "query_opportunities": len(query_opportunities),
            "page_two_keywords": len(page_two_keywords),
            "ranking_opportunities": len(ranking_opportunities),
            "ranking_bucket_counts": ranking_bucket_counts,
            "queries_below_reliable_sample": sum(1 for row in query_rows if float(row.get("impressions", 0) or 0) < 100),
            "page_opportunities": sum(1 for item in priorities["priorities"] if any(reason in item["reasons"] for reason in ("HIGH_IMPRESSIONS_LOW_CTR", "RANKING_NEAR_PAGE_ONE"))),
            "pages_in_technical_backlog": sum(1 for item in priorities["priorities"] if any(reason != "NO_SEARCH_CONSOLE_ROW" for reason in item["reasons"])),
        },
        "important_limit": (
            "Search Console reports sampled/available performance rows, not a complete index inventory. "
            "No query rows means no query-level opportunity can be inferred; it does not prove that no searches exist."
        ),
        "technical_audit_summary": audit.get("summary", {}),
        "url_inspection": index_summary,
        "page_priorities": priorities,
        "query_opportunities": query_opportunities[:250],
        "page_two_keywords": page_two_keywords,
        "ranking_opportunities": ranking_opportunities,
        "ranking_bucket_counts": ranking_bucket_counts,
        "page_metrics": page_rows,
        "query_metrics": query_rows,
        "previous_page_metrics": previous_page_rows,
        "previous_query_metrics": previous_query_rows,
    }


def main() -> int:
    site = os.getenv("SEARCH_CONSOLE_SITE_URL", BLOG_URL).strip()
    if not site:
        raise RuntimeError("SEARCH_CONSOLE_SITE_URL is empty.")
    days = max(7, min(90, int(os.getenv("SEARCH_CONSOLE_DAYS", "28"))))
    cairo_today = datetime.now(CAIRO).date()
    end_date = cairo_today - timedelta(days=2)
    start_date = end_date - timedelta(days=days - 1)
    previous_end = start_date - timedelta(days=1)
    previous_start = previous_end - timedelta(days=days - 1)

    service = _gsc_service()
    page_rows = _query(service, site, start_date.isoformat(), end_date.isoformat(), ["page"])
    query_rows = _query(service, site, start_date.isoformat(), end_date.isoformat(), ["query", "page"])
    previous_page_rows = _query(service, site, previous_start.isoformat(), previous_end.isoformat(), ["page"])
    previous_query_rows = _query(service, site, previous_start.isoformat(), previous_end.isoformat(), ["query", "page"])

    audit = json.loads(Path("artifacts/seo-audit/report.json").read_text(encoding="utf-8"))
    audit_urls = [row.get("url", "") for row in audit.get("posts", []) if row.get("url")]
    # URL Inspection is quota-limited and sequential; rotate a small daily slice.
    index_limit = max(1, min(200, int(os.getenv("SEARCH_CONSOLE_INDEX_INSPECTION_LIMIT", "40"))))
    audit_urls = select_daily_inspection_urls(audit_urls, index_limit, cairo_today.toordinal())
    index_rows = inspect_index_status(service, site, audit_urls, limit=index_limit)
    print(f"Search Console URL inspection: selected={len(audit_urls)}; configured_daily_limit={index_limit}; total_candidates={len([row for row in audit.get('posts', []) if row.get('url')])}")
    snapshot = build_growth_snapshot(
        audit, page_rows, query_rows, start_date.isoformat(), end_date.isoformat(),
        index_rows=index_rows, previous_page_rows=previous_page_rows,
        previous_query_rows=previous_query_rows,
    )

    out = Path("artifacts/seo-audit")
    out.mkdir(parents=True, exist_ok=True)
    (out / "search-console-growth.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (out / "search-console-pages.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["page", "clicks", "impressions", "ctr", "position"])
        writer.writeheader()
        writer.writerows(page_rows)
    with (out / "search-console-queries.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["query", "page", "query_page_key", "clicks", "impressions", "ctr", "position"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(query_rows)
    with (out / "page-two-keywords.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["query", "page", "article_title", "position", "impressions", "clicks", "ctr_percent", "intent", "recommended_action", "optimization_brief"]
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(snapshot["page_two_keywords"])
    (out / "page-two-keywords.json").write_text(
        json.dumps(snapshot["page_two_keywords"], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    ranking_fields = ["query", "page", "article_title", "position", "ranking_bucket", "impressions", "clicks", "ctr_percent", "intent", "recommended_action", "optimization_brief"]
    with (out / "ranking-opportunities.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ranking_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(snapshot["ranking_opportunities"])
    (out / "ranking-opportunities.json").write_text(
        json.dumps(snapshot["ranking_opportunities"], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "growth-priorities.json").write_text(
        json.dumps(snapshot["page_priorities"], ensure_ascii=False, indent=2), encoding="utf-8"
    )

    from search_console_growth_ledger import write_growth_ledger
    from sheets import create_service
    sheet_service = create_service(_service_account_info())
    ledger_result = write_growth_ledger(snapshot, sheet_service, _sheet_id())
    print(json.dumps({
        "measurement": snapshot["measurement"],
        "comparison": snapshot["comparison"],
        "ledger": ledger_result,
        "url_inspection": {
            key: value for key, value in snapshot["url_inspection"].items() if key != "results"
        },
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())