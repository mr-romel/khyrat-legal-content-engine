from __future__ import annotations

import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from urllib.parse import urljoin
from urllib.parse import urlparse

import requests

BLOG_URL = "https://askmahmoudkhyrat.blogspot.com/"
TIMEOUT = 20
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KhyratLegalSEOAudit/1.0)"}


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", unescape(str(value or ""))).strip()


def norm_title(value: str) -> str:
    value = clean(value).casefold()
    value = re.sub(r"[ـًٌٍَُِّْٰ]", "", value)
    value = re.sub(r"[إأآٱ]", "ا", value).replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.findall(r"[\w\u0600-\u06ff]+", value))


def extract_structured_data(html: str) -> tuple[list[str], int]:
    """Return Schema.org @types and count of malformed JSON-LD script blocks."""
    types: set[str] = set()
    invalid = 0

    def walk(value: object) -> None:
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            raw_type = value.get("@type", [])
            values = raw_type if isinstance(raw_type, list) else [raw_type]
            for item in values:
                if isinstance(item, str) and item.strip():
                    types.add(item.strip().rsplit("/", 1)[-1])
            for key, nested in value.items():
                if key not in {"@type", "@context"} and isinstance(nested, (dict, list)):
                    walk(nested)

    scripts = re.findall(
        r"""<script\b(?=[^>]*type=["']application/ld\+json["'])[^>]*>(.*?)</script\s*>""",
        str(html or ""), re.I | re.S,
    )
    for raw in scripts:
        try:
            walk(json.loads(unescape(raw).strip()))
        except (TypeError, ValueError, json.JSONDecodeError):
            invalid += 1
    return sorted(types), invalid


def has_meta_property(html: str, property_name: str) -> bool:
    """Check Open Graph metadata regardless of attribute order."""
    for tag in re.findall(r"""<meta\b[^>]*>""", str(html or ""), re.I):
        prop = re.search(r"""\bproperty=["']([^"']+)["']""", tag, re.I)
        if prop and prop.group(1).strip().casefold() == property_name.casefold():
            content = re.search(r"""\bcontent=["']([^"']*)["']""", tag, re.I)
            return bool(content and content.group(1).strip())
    return False


def fetch(url: str) -> tuple[int, str, str]:
    response = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    return response.status_code, response.url, response.text


def run(output_dir: str = "artifacts/seo-audit") -> dict:
    session = requests.Session()
    session.headers.update(HEADERS)
    findings: list[dict] = []
    checks: list[dict] = []

    def check(name: str, url: str, required: bool = True) -> tuple[int | None, str, str]:
        try:
            response = None
            for attempt in range(3):
                try:
                    response = session.get(url, timeout=TIMEOUT, allow_redirects=True)
                except requests.RequestException:
                    if attempt == 2:
                        raise
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if response.status_code not in {408, 425, 429, 500, 502, 503, 504} or attempt == 2:
                    break
                time.sleep(1.5 * (attempt + 1))
            ok = 200 <= response.status_code < 300
            checks.append({"name": name, "url": url, "final_url": response.url,
                           "status": response.status_code, "ok": ok, "required": required})
            if not ok and required:
                findings.append({"severity": "HIGH", "code": "ENDPOINT_HTTP_ERROR",
                                 "message": f"{name} returned HTTP {response.status_code}", "url": url})
            return response.status_code, response.url, response.text
        except requests.RequestException as exc:
            checks.append({"name": name, "url": url, "final_url": "", "status": None,
                           "ok": False, "required": required, "error": str(exc)})
            if required:
                findings.append({"severity": "HIGH", "code": "ENDPOINT_UNREACHABLE",
                                 "message": f"{name} could not be fetched: {exc}", "url": url})
            return None, "", ""

    base = BLOG_URL.rstrip("/")
    _, _, home = check("homepage", base + "/")
    _, _, feed = check("public_posts_feed", base + "/feeds/posts/default?alt=json&max-results=500")
    _, _, sitemap = check("sitemap", base + "/sitemap.xml")
    _, _, robots = check("robots_txt", base + "/robots.txt", required=False)

    # Never audit stale, hard-coded sample URLs. Real article URLs are
    # discovered from the live Blogger feed below and checked individually.
    entries: list[dict] = []
    try:
        data = json.loads(feed) if feed else {}
        raw_entries = data.get("feed", {}).get("entry", [])
        for entry in raw_entries:
            title = clean((entry.get("title") or {}).get("$t", ""))
            content_html = str((entry.get("content") or {}).get("$t", "") or "")
            content = clean(re.sub(r"<[^>]+>", " ", content_html))
            links = entry.get("link", [])
            url = next((x.get("href", "") for x in links if x.get("rel") == "alternate"), "")
            published = clean((entry.get("published") or {}).get("$t", ""))
            updated = clean((entry.get("updated") or {}).get("$t", ""))
            if title:
                entries.append({"title": title, "normalized_title": norm_title(title),
                                "url": url, "content_chars": len(content), "content_html": content_html,
                                "published": published, "updated": updated})
        checks.append({"name": "feed_parse", "ok": bool(entries), "entry_count": len(entries)})
        if not entries:
            findings.append({"severity": "HIGH", "code": "EMPTY_OR_INVALID_FEED",
                             "message": "The public Blogger feed parsed but returned no titled posts."})
    except (ValueError, TypeError, AttributeError) as exc:
        findings.append({"severity": "HIGH", "code": "FEED_PARSE_ERROR",
                         "message": f"Could not parse Blogger JSON feed: {exc}"})

    # Inspect real public article HTML, not only Blogger's feed metadata.
    # This detects missing/weak snippets, canonical mistakes and index-blocking
    # directives on actual URLs that readers and crawlers can reach.
    page_audits = []
    max_article_pages = max(1, min(500, int(os.getenv("SEO_AUDIT_MAX_ARTICLE_PAGES", "150"))))
    for item in entries[:max_article_pages]:
        url = item.get("url", "")
        if not url:
            continue
        status, final_url, page_html = check("article_page", url, required=False)
        if status == 429:
            findings.append({"severity": "LOW", "code": "ARTICLE_FETCH_RATE_LIMITED",
                             "message": "The audit request was rate-limited; this is not evidence that the public article is unavailable.",
                             "title": item["title"], "url": url, "final_url": final_url})
            continue
        if status is None or not (200 <= status < 300):
            severity = "HIGH" if status is None or status in {401, 403, 404, 410} else "MEDIUM"
            findings.append({"severity": severity, "code": "ARTICLE_HTTP_ERROR",
                             "message": f"Public article URL returned HTTP {status if status is not None else 'unreachable'}.",
                             "title": item["title"], "url": url, "final_url": final_url})
            continue
        title_match = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.I | re.S)
        title_tag = clean(re.sub(r"<[^>]+>", " ", title_match.group(1))) if title_match else ""
        desc_match = re.search(r"<meta[^>]+name=['\\\"]description['\\\"][^>]+content=['\\\"]([^'\\\"]*)", page_html, re.I)
        if not desc_match:
            desc_match = re.search(r"<meta[^>]+content=['\\\"]([^'\\\"]*)['\\\"][^>]+name=['\\\"]description['\\\"]", page_html, re.I)
        meta_description = clean(desc_match.group(1)) if desc_match else ""
        canonical_match = re.search(r"<link[^>]+rel=['\\\"]canonical['\\\"][^>]+href=['\\\"]([^'\\\"]+)", page_html, re.I)
        if not canonical_match:
            canonical_match = re.search(r"<link[^>]+href=['\\\"]([^'\\\"]+)['\\\"][^>]+rel=['\\\"]canonical['\\\"]", page_html, re.I)
        canonical = canonical_match.group(1).strip() if canonical_match else ""
        h1_count = len(re.findall(r"<h1\b", page_html, re.I))
        image_tags = re.findall(r"<img\b[^>]*>", page_html, re.I)
        images_missing_alt = sum(1 for tag in image_tags if not re.search(r"\balt=['\"][^'\"]+['\"]", tag, re.I))
        noindex = bool(re.search(r"<meta[^>]+name=['\\\"]robots['\\\"][^>]+content=['\\\"][^'\\\"]*noindex", page_html, re.I))
        schema_types, invalid_json_ld = extract_structured_data(page_html)
        has_article_schema = bool(set(schema_types) & {"Article", "BlogPosting", "NewsArticle"})
        has_og_title = has_meta_property(page_html, "og:title")
        has_og_description = has_meta_property(page_html, "og:description")
        page = {"title": item["title"], "url": url, "http_status": status,
                "html_title": title_tag, "meta_description": meta_description,
                "canonical": canonical, "h1_count": h1_count,
                "images": len(image_tags), "images_missing_alt": images_missing_alt,
                "structured_data_types": schema_types, "has_article_schema": has_article_schema,
                "invalid_json_ld_blocks": invalid_json_ld,
                "has_og_title": has_og_title, "has_og_description": has_og_description,
                "noindex": noindex}
        page_audits.append(page)
        # Keep the audit comprehensive without hammering Blogger's public pages.
        time.sleep(0.12)
        if noindex:
            findings.append({"severity": "HIGH", "code": "ARTICLE_NOINDEX",
                             "message": "Article page contains a noindex directive.", "title": item["title"], "url": url})
        if not meta_description:
            findings.append({"severity": "MEDIUM", "code": "MISSING_META_DESCRIPTION",
                             "message": "No meta description was detected on the public article HTML.", "title": item["title"], "url": url})
        elif len(meta_description) < 70 or len(meta_description) > 180:
            findings.append({"severity": "LOW", "code": "META_DESCRIPTION_LENGTH",
                             "message": f"Meta description length is {len(meta_description)} characters; review for concise, complete search intent coverage.",
                             "title": item["title"], "url": url})
        if not title_tag:
            findings.append({"severity": "MEDIUM", "code": "MISSING_HTML_TITLE",
                             "message": "No HTML title tag was detected.", "title": item["title"], "url": url})
        if not canonical:
            findings.append({"severity": "MEDIUM", "code": "MISSING_CANONICAL",
                             "message": "No canonical link was detected in public HTML.", "title": item["title"], "url": url})
        elif canonical.rstrip("/") != url.rstrip("/"):
            findings.append({"severity": "HIGH", "code": "CANONICAL_MISMATCH",
                             "message": f"Canonical points to {canonical}, not this article URL.", "title": item["title"], "url": url})
        if h1_count != 1:
            findings.append({"severity": "LOW", "code": "H1_COUNT",
                             "message": f"Expected one primary H1; detected {h1_count}.", "title": item["title"], "url": url})
        if images_missing_alt:
            findings.append({"severity": "LOW", "code": "IMAGE_ALT_MISSING",
                             "message": f"{images_missing_alt} of {len(image_tags)} images have no alt text.", "title": item["title"], "url": url})
        if invalid_json_ld:
            findings.append({"severity": "MEDIUM", "code": "INVALID_JSON_LD",
                             "message": f"{invalid_json_ld} JSON-LD block(s) could not be parsed.", "title": item["title"], "url": url})
        if not has_article_schema:
            findings.append({"severity": "LOW", "code": "MISSING_ARTICLE_STRUCTURED_DATA",
                             "message": "No Article/BlogPosting structured data detected; review whether valid article schema can be added by the Blogger theme.", "title": item["title"], "url": url})
        if not has_og_title or not has_og_description:
            findings.append({"severity": "LOW", "code": "OPEN_GRAPH_METADATA_INCOMPLETE",
                             "message": "Open Graph title or description is missing; social preview metadata should be reviewed.", "title": item["title"], "url": url})

    description_counts = Counter(
        norm_title(page.get("meta_description", ""))
        for page in page_audits if norm_title(page.get("meta_description", ""))
    )
    duplicate_description_pages = []
    duplicate_description_groups = []
    grouped_descriptions = {}
    for page in page_audits:
        normalized_description = norm_title(page.get("meta_description", ""))
        if normalized_description and description_counts[normalized_description] > 1:
            duplicate_description_pages.append(page["url"])
            grouped_descriptions.setdefault(normalized_description, {
                "description": page.get("meta_description", ""),
                "count": description_counts[normalized_description],
                "urls": [],
            })["urls"].append(page["url"])
            findings.append({
                "severity": "MEDIUM",
                "code": "DUPLICATE_META_DESCRIPTION",
                "message": f"Meta description is repeated across {description_counts[normalized_description]} audited articles; write a page-specific snippet matching this article's search intent.",
                "title": page["title"],
                "url": page["url"],
            })
    duplicate_description_groups = list(grouped_descriptions.values())

    counts = Counter(x["normalized_title"] for x in entries if x["normalized_title"])
    for item in entries:
        if counts[item["normalized_title"]] > 1:
            findings.append({"severity": "MEDIUM", "code": "DUPLICATE_TITLE",
                             "message": f"Exact normalized title appears {counts[item['normalized_title']]} times.",
                             "title": item["title"], "url": item["url"]})
        if item["content_chars"] < 500:
            findings.append({"severity": "MEDIUM", "code": "THIN_OR_EMPTY_POST",
                             "message": f"Post content has only {item['content_chars']} extracted characters; review manually.",
                             "title": item["title"], "url": item["url"]})
        if not item["url"]:
            findings.append({"severity": "HIGH", "code": "MISSING_PUBLIC_PERMALINK",
                             "message": "Feed entry has no alternate permalink.", "title": item["title"]})
        elif urlparse(item["url"]).netloc != urlparse(base).netloc:
            findings.append({"severity": "LOW", "code": "EXTERNAL_ALTERNATE_URL",
                             "message": "Alternate permalink points outside the configured blog host.",
                             "title": item["title"], "url": item["url"]})

    # Audit contextual links between posts present in the public Blogger feed.
    known_urls = {str(item.get("url", "")).split("#", 1)[0].rstrip("/") for item in entries if item.get("url")}
    internal_link_count = 0
    posts_without_internal_links = []
    for item in entries:
        hrefs = re.findall("href=[\\\"']([^\\\"']+)[\\\"']", item.get("content_html", ""), flags=re.I)
        links = []
        for href in hrefs:
            absolute = urljoin(item.get("url", ""), unescape(href)).split("#", 1)[0].rstrip("/")
            parsed = urlparse(absolute)
            if parsed.scheme in {"http", "https"} and parsed.netloc.casefold() == urlparse(base).netloc.casefold() and absolute in known_urls and absolute != str(item.get("url", "")).rstrip("/") and absolute not in links:
                links.append(absolute)
        item["internal_links_to_known_posts"] = links
        internal_link_count += len(links)
        if not links and item.get("url"):
            posts_without_internal_links.append({"title": item["title"], "url": item["url"]})
            findings.append({"severity": "MEDIUM", "code": "NO_INTERNAL_POST_LINKS", "message": "No contextual link to another post in the public feed was detected.", "title": item["title"], "url": item["url"]})

    sitemap_urls = []
    is_sitemap_index = False
    try:
        root = ET.fromstring(sitemap) if sitemap else None
        if root is not None:
            sitemap_urls = [node.text.strip().split("#", 1)[0].rstrip("/")
                            for node in root.iter()
                            if node.tag.endswith("loc") and node.text and node.text.strip()]
            checks.append({"name": "sitemap_parse", "ok": bool(sitemap_urls),
                           "url_count": len(sitemap_urls)})
            if not sitemap_urls:
                findings.append({"severity": "MEDIUM", "code": "SITEMAP_NO_URLS",
                                 "message": "Sitemap returned successfully but no loc URLs were parsed."})
            if root.tag.endswith("sitemapindex"):
                is_sitemap_index = True
                findings.append({"severity": "LOW", "code": "SITEMAP_INDEX",
                                 "message": "Sitemap endpoint is an index; nested sitemap URLs are listed but not fetched individually."})
    except ET.ParseError as exc:
        findings.append({"severity": "HIGH", "code": "SITEMAP_PARSE_ERROR",
                         "message": f"Sitemap is not valid XML: {exc}"})

    sitemap_url_set = set(sitemap_urls)
    feed_url_set = {str(item.get("url", "")).split("#", 1)[0].rstrip("/") for item in entries if item.get("url")}
    missing_from_sitemap = sorted(feed_url_set - sitemap_url_set) if sitemap_urls and not is_sitemap_index else []
    if sitemap_urls and not is_sitemap_index:
        checks.append({"name": "feed_permalink_coverage_in_sitemap",
                       "ok": not missing_from_sitemap,
                       "feed_urls": len(feed_url_set),
                       "missing_count": len(missing_from_sitemap)})
        for missing_url in missing_from_sitemap:
            findings.append({"severity": "MEDIUM", "code": "FEED_URL_NOT_IN_SITEMAP",
                             "message": "Public feed permalink was not found in the sitemap response.",
                             "url": missing_url})

    latest_updated = max((x["updated"] for x in entries if x["updated"]), default="")
    latest_published = max((x["published"] for x in entries if x["published"]), default="")
    # This is a public-feed audit, not evidence of Google crawling or indexing.
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "blog_url": base,
        "audit_scope": "Public HTTP endpoints, Blogger feed metadata, duplicate normalized titles and meta descriptions, and basic content-length flags.",
        "important_limit": "This report does not measure Googlebot crawl, indexing, search impressions, or clicks. Use Search Console for those metrics.",
        "summary": {
            "posts_in_feed": len(entries),
            "sitemap_urls": len(sitemap_urls),
            "internal_links_between_posts": internal_link_count,
            "posts_without_internal_links": len(posts_without_internal_links),
            "article_pages_audited": len(page_audits),
            "articles_missing_meta_description": sum(1 for x in page_audits if not x["meta_description"]),
            "articles_with_duplicate_meta_descriptions": len(set(duplicate_description_pages)),
            "articles_missing_canonical": sum(1 for x in page_audits if not x["canonical"]),
            "articles_with_noindex": sum(1 for x in page_audits if x["noindex"]),
            "feed_urls_missing_from_sitemap": len(missing_from_sitemap),
            "checks_passed": sum(1 for x in checks if x.get("ok")),
            "checks_total": len(checks),
            "high_findings": sum(1 for x in findings if x["severity"] == "HIGH"),
            "medium_findings": sum(1 for x in findings if x["severity"] == "MEDIUM"),
            "latest_published_at": latest_published,
            "latest_updated_at": latest_updated,
        },
        "checks": checks,
        "findings": findings,
        "posts_without_internal_links": posts_without_internal_links,
        "duplicate_meta_description_groups": duplicate_description_groups,
        "feed_urls_missing_from_sitemap": missing_from_sitemap,
        "posts": entries,
        "article_pages": page_audits,
    }
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Blogger SEO Technical Snapshot",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Blog: {base}",
        f"- Posts in public feed: {len(entries)}",
        f"- URLs found in sitemap: {len(sitemap_urls)}",
        f"- Public article pages audited: {len(page_audits)}",
        f"- Internal links between known posts: {internal_link_count}",
        f"- Posts without detected internal links: {len(posts_without_internal_links)}",
        f"- Articles with duplicate meta descriptions: {len(set(duplicate_description_pages))}",
        f"- Feed URLs missing from sitemap response: {len(missing_from_sitemap)}",
        f"- Latest published timestamp in feed: {latest_published or 'not available'}",
        f"- Latest updated timestamp in feed: {latest_updated or 'not available'}",
        f"- Findings: {len(findings)} (high={report['summary']['high_findings']}, medium={report['summary']['medium_findings']})",
        "",
        "> This snapshot does not establish when Google last crawled or indexed any page. Check Search Console URL Inspection, Page indexing and Performance reports.",
        "",
        "## Endpoint checks",
        "",
    ]
    for item in checks:
        lines.append(f"- {'PASS' if item.get('ok') else 'FAIL'} — {item['name']}: HTTP {item.get('status', 'n/a')}; {item.get('url', '')}")
    lines += ["", "## Findings", ""]
    if not findings:
        lines.append("No automated findings. This is not a guarantee of indexability or content quality.")
    else:
        for item in findings:
            lines.append(f"- **{item['severity']} / {item['code']}** — {item['message']} {item.get('url', '')}")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    result = run()
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    # Findings are actionable report output, not a reason to block daily Search Console measurement.