"""Shared SEO, AEO, GEO and ASO standards for the Khyrat publishing system.

SEO/AEO/GEO apply to public web and social content. ASO is deliberately
separate and only produces store metadata when an actual app listing is being
prepared; it must never be applied to ordinary legal posts or reels.
"""
from __future__ import annotations

import re
from typing import Any

ARABIC_WORDS = re.compile(r"[\\u0621-\\u064a\\u0660-\\u0669A-Za-z0-9]+")
QUESTION_MARKERS = ("؟", "هل ", "كيف ", "ازاي ", "إزاي ", "ما هي", "ما هو", "متى ", "لماذا ")
SERVICE_MARKERS = ("محامي", "مكتب محاماة", "استشارة", "توكيل", "خدمات قانونية", "صياغة عقد", "مراجعة عقد")
HOW_TO_MARKERS = ("ازاي", "إزاي", "كيف", "ماذا أفعل", "أعمل إيه", "اعمل ايه")


def clean_text(value: Any, limit: int = 5000) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = re.sub(r"\\s+", " ", text).strip()
    return text[:limit]


def infer_search_intent(topic: str, content: str = "") -> str:
    text = f"{topic} {content}".casefold()
    if any(term in text for term in SERVICE_MARKERS):
        return "SERVICE"
    if any(term in text for term in HOW_TO_MARKERS):
        return "HOW_TO"
    if any(term in text for term in QUESTION_MARKERS):
        return "QUESTION"
    return "INFORMATIONAL"


def extract_direct_answer(content: str, limit: int = 320) -> str:
    text = clean_text(content)
    if not text:
        return ""
    # Prefer the first complete sentence, preserving a useful stand-alone answer.
    parts = re.split(r"(?<=[.!؟])\\s+", text)
    answer = next((part.strip() for part in parts if len(part.strip()) >= 35), text)
    return answer[:limit].rstrip(" ،؛:") 


def build_visibility_brief(*, topic: str, content: str = "", platform: str = "BLOGGER",
                           jurisdiction: str = "مصر", observed_queries: list[str] | None = None) -> dict[str, Any]:
    """Create a reusable, evidence-aware brief; never invent search-volume or rank data."""
    clean_topic = clean_text(topic, 180)
    body = clean_text(content)
    intent = infer_search_intent(clean_topic, body)
    queries = []
    for query in observed_queries or []:
        value = clean_text(query, 180)
        if value and value.casefold() not in {x.casefold() for x in queries}:
            queries.append(value)
    return {
        "platform": str(platform or "BLOGGER").upper(),
        "primary_topic": clean_topic,
        "search_intent": intent,
        "jurisdiction": jurisdiction,
        "seo": {
            "primary_phrase": clean_topic,
            "semantic_terms": [],
            "observed_queries": queries,
            "keyword_stuffing": False,
            "unique_search_intent_required": True,
        },
        "aeo": {
            "direct_answer": extract_direct_answer(body),
            "question_headings": True,
            "include_conditions_exceptions_steps": True,
            "standalone_answer_blocks": True,
        },
        "geo": {
            "entity_context": jurisdiction,
            "authoritative_sources_required": True,
            "distinguish_law_case_law_and_analysis": True,
            "quote_ready_factual_passages": True,
            "never_claim_ai_citation_or_visibility": True,
        },
        "platform_rules": {
            "adapt_length_and_format": True,
            "avoid_duplicate_cross_posting": True,
            "use_native_platform_metadata": True,
        },
        "measurement": {
            "search_console": "Use observed clicks, impressions, CTR and position when available",
            "analytics": "Measure qualified visits and contact actions, not impressions alone",
            "no_fabricated_metrics": True,
        },
    }


def build_aso_listing(*, app_name: str, short_description: str, full_description: str,
                      platform: str, keywords: str = "") -> dict[str, str]:
    """Validate supplied, factual app-store copy against common listing field limits.

    This does not submit a listing. Feature claims must be supplied and verified
    by the app owner; the function will not invent app capabilities.
    """
    store = str(platform or "").strip().lower()
    if store not in {"google_play", "app_store"}:
        raise ValueError("platform must be google_play or app_store")
    name = clean_text(app_name, 100)
    short = clean_text(short_description, 500)
    full = clean_text(full_description, 6000)
    if not name or not short or not full:
        raise ValueError("App name, short description and full description are required.")
    if len(name) > 30:
        raise ValueError("App title exceeds the 30-character store listing limit.")
    if store == "google_play" and len(short) > 80:
        raise ValueError("Google Play short description exceeds 80 characters.")
    if store == "app_store" and len(short) > 30:
        raise ValueError("App Store subtitle exceeds 30 characters.")
    if store == "google_play" and len(full) > 4000:
        raise ValueError("Google Play full description exceeds 4000 characters.")
    if store == "app_store" and len(keywords.encode("utf-8")) > 100:
        raise ValueError("App Store keyword field exceeds 100 UTF-8 bytes.")
    return {
        "platform": store,
        "app_name": name,
        "short_description": short,
        "full_description": full,
        "keywords": clean_text(keywords, 500),
        "submission_status": "DRAFT_ONLY",
    }
