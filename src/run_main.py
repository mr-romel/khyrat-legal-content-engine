from __future__ import annotations

import os

from datetime import datetime, timedelta
import json
import re
from pathlib import Path

import gemini
import main as production_main
from content_planner import classify
from content_similarity import highest_similarity
from content_style_v3 import build_style_context
from decision_engine import choose_due_row
from gemini_runtime import generate_post as resilient_generate_post
from monthly_recycler import recycle_month_if_needed
from post_bank import build_previous_context, get_bank_rows
from sheets import create_service, ensure_headers, get_values, row_to_dict, update_row
from telegram_publication import send_single_publication_message, send_single_status_message
from utils import now_cairo, parse_date, parse_time, sheet_name_from_range


def _diverse_generate_post(*, api_key, model, topic, legal_sources, previous_context="", **kwargs):
    style_context = build_style_context(topic, salt=now_cairo().strftime("%Y-%m-%d-%H"))
    linkedin_context = (
        "\n\nLINKEDIN B2B AUTHORING RULES:\n"
        "This content will be adapted for LinkedIn and must not read like a short Facebook legal tip. "
        "The LinkedIn version must be materially longer, substantive, and useful to companies and decision-makers. "
        "Target business owners, CEOs, HR leaders, legal departments, operations managers, and people responsible for contracts and compliance. "
        "Build around a real business problem, the legal risk or operational consequence, what management should check before acting, "
        "and a practical decision point. Explain the business impact, not just the legal rule. "
        "Use a professional Egyptian lawyer voice: natural, experienced, direct, and readable. "
        "Prefer roughly 220-280 Arabic words for the LinkedIn version; stay concise enough for LinkedIn character limits. "
        "Do not pad the post with generic advice, repeated conclusions, or a sales pitch. "
        "Use a soft, context-driven CTA only when it naturally leads to discussion or a professional inquiry. "
        "The final LinkedIn post should have enough substance that a company decision-maker can learn something and see why legal review matters. "
        "Write to companies, management teams, legal departments, HR, compliance and operations; never address an individual reader as أنت/إنت/عندك. "
        "Do not use one-to-one consumer advice framing. Prefer الشركات/الإدارة/الجهة/المسؤول داخل الشركة and describe decisions at organizational level."
    )
    combined_context = f"{previous_context}\n\n{style_context}{linkedin_context}".strip()
    return resilient_generate_post(api_key=api_key, model=model, topic=topic, legal_sources=legal_sources, previous_context=combined_context, **kwargs)


gemini.generate_post = _diverse_generate_post
_original_prepare_editorial_assets = production_main._prepare_editorial_assets
_original_log_publication = production_main.log_publication
_latest_editorial: dict = {}


def _linkedin_word_count(text: str) -> int:
    return len(str(text or "").strip().split())


def _linkedin_needs_completion(text: str) -> bool:
    compact = " ".join(str(text or "").strip().split())
    if not compact:
        return True
    if re.search(r"(?:\.\.\.|…)$", compact):
        return True
    if re.search(r"\s(?:و|أو|لكن|لأن|لذلك|ثم|كما|بحيث|التي|الذي)$", compact):
        return True
    return False


def _clean_linkedin_ellipsis(text: str) -> str:
    return re.sub(r"\.{3}|…", ".", str(text or "")).strip()


def _fit_linkedin_char_limit(text: str, *, api_key: str, model: str, topic: str, legal_sources: str, max_chars: int = 2600) -> str:
    text = _clean_linkedin_ellipsis(text)
    if len(text) <= max_chars:
        return text
    prompt = (
        "LINKEDIN CHARACTER-LIMIT REPAIR:\n"
        f"Rewrite this complete LinkedIn post to fit within {max_chars} characters. "
        "Preserve the core legal meaning, practical business analysis, qualifications, and conclusion. "
        "Target 220-260 words and no more than the stated character limit. Remove repetition and low-value wording by rewriting whole sentences, not by cutting sentences. "
        "Preserve legal qualifications and the practical decision point. The result MUST end with a complete thought and natural punctuation. Never use '...' or '…'. "
        "Return only the finished LinkedIn post.\n\n"
        f"Topic: {topic}\nLegal sources: {legal_sources or 'none'}\n\nPost:\n{text}"
    )
    candidate = ""
    for attempt in range(2):
        repair_prompt = prompt
        if attempt == 1:
            repair_prompt += (
                "\n\nFINAL COMPRESSION PASS: Rewrite more decisively in 190-230 words, "
                "remove secondary examples and repeated explanation, preserve every legal qualification, "
                "and stay at least 150 characters below the hard limit. Do not truncate or use ellipses."
            )
        result = _diverse_generate_post(
            api_key=api_key,
            model=model,
            topic=topic,
            legal_sources=legal_sources,
            previous_context=repair_prompt,
        )
        candidate = _clean_linkedin_ellipsis(str(result.get("post", "") or "").strip())
        if candidate and len(candidate) <= max_chars and not _linkedin_needs_completion(candidate):
            return candidate
    raise RuntimeError(
        f"LinkedIn post is {len(text)} characters; two complete-sentence compression attempts failed "
        f"to produce a safe version within {max_chars} characters. No text was truncated."
    )


def _strengthen_linkedin_post(post: str, *, api_key: str = "", model: str = "", topic: str = "", legal_sources: str = "") -> str:
    """Prevent LinkedIn from becoming short, truncated, or AI-styled."""
    text = _clean_linkedin_ellipsis(str(post or "").strip())
    if not text:
        return text

    minimum_words = 200
    target_words = 250
    current_words = _linkedin_word_count(text)
    if current_words >= minimum_words and len(text) <= 2600 and not _linkedin_needs_completion(text) and not re.search(r"\b(?:أنت|إنت|انت|عندك|عندكم)\b|\bلو\s+(?:أنت|إنت|انت|عندك|عندكم)", text):
        return text
    if current_words >= minimum_words and len(text) > 2600 and not _linkedin_needs_completion(text):
        fitted = _fit_linkedin_char_limit(text, api_key=api_key, model=model, topic=topic, legal_sources=legal_sources, max_chars=2600)
        print(f"LinkedIn length gate: compressed {len(text)} -> {len(fitted)} characters without truncation.")
        return fitted

    expansion_context = (
        "CURRENT LINKEDIN DRAFT THAT IS TOO SHORT:\n"
        f"{text}\n\n"
        "EXPANSION/COMPLETION REQUIREMENT:\n"
        f"Write a complete, substantive Egyptian legal-business LinkedIn post of approximately {target_words} words and never fewer than {minimum_words} words. "
        "If the draft is already substantive, preserve its useful content and repair/complete its ending instead of shortening it. "
        "Preserve the legal meaning and any legally important qualifications already present. Do not merely repeat or pad the existing paragraphs. "
        "Add useful analysis: the practical business problem, who inside a company should care, the legal/operational risk, what documents or facts management should check, "
        "the decision points before acting, a realistic example or scenario where appropriate, and a concise conclusion. "
        "The post MUST end with a complete thought and a natural sentence ending. Never end with '...', '…', a comma, a colon, or a dangling conjunction such as 'و'. "
        "Do not use ellipses anywhere in the post. Keep a professional Egyptian lawyer voice. Do not turn it into a sales pitch, generic motivational post, or list of empty tips. "
        "Do not mention that you are expanding or repairing a draft. The post is B2B/company-facing: never address a private individual directly and never use أنت/إنت/عندك. Use organizational language such as الشركة، الإدارة، الإدارة القانونية، الموارد البشرية، الامتثال، المسؤول المختص. Return only the finished LinkedIn post."
    )
    try:
        expanded = _diverse_generate_post(
            api_key=api_key,
            model=model,
            topic=topic,
            legal_sources=legal_sources,
            previous_context=expansion_context,
        )
        candidate = str(expanded.get("post", "") or "").strip()
        candidate = _clean_linkedin_ellipsis(candidate)
        if _linkedin_word_count(candidate) >= minimum_words and not _linkedin_needs_completion(candidate):
            candidate = _fit_linkedin_char_limit(candidate, api_key=api_key, model=model, topic=topic, legal_sources=legal_sources)
            print(f"LinkedIn depth gate: completed {current_words} -> {_linkedin_word_count(candidate)} words / {len(candidate)} chars.")
            return candidate
        if candidate:
            text = candidate
    except Exception as exc:
        print(f"LinkedIn depth gate expansion unavailable; using structured fallback: {exc}")

    # Safety fallback: add substantive business analysis instead of allowing a short post through.
    fallback = (
        "\n\nمن زاوية الإدارة، المهم هنا مش بس معرفة القاعدة القانونية، لكن ترجمتها إلى قرار عملي. قبل توقيع العقد أو اتخاذ الإجراء، لازم المسؤول المختص يراجع الوقائع والمستندات المرتبطة بالموضوع، ويحدد بوضوح مين عليه الالتزام، وإيه المستند اللي يثبت تنفيذه، وإيه النتيجة لو حصل إخلال أو تأخير. النقطة دي بتفرق جدًا بين إدارة المخاطر قبل المشكلة وبين محاولة علاجها بعد ما تتحول لنزاع.\n\n"
        "كمان لازم يتراجع أثر القرار على التشغيل والتكلفة والعلاقة مع الطرف الآخر. أحيانًا يكون التصرف صحيحًا من الناحية القانونية في الأصل، لكن طريقة تنفيذه أو صياغة المستندات المصاحبة له تخلق نزاعًا كان ممكن تجنبه. لذلك الأفضل إن المراجعة القانونية ما تكونش مجرد سؤال: هل ده قانوني؟ وإنما تشمل أيضًا: ما المخاطر؟ ما البدائل؟ وما الإجراء أو المستند الذي يقلل احتمال النزاع ويحافظ على موقف الشركة إذا وقع الخلاف؟\n\n"
        "وعمليًا، أي شركة تتعامل مع المسألة دي بشكل منظم هتحتاج تحدد المستندات الأساسية، المسؤول عن اتخاذ القرار، المواعيد والالتزامات، وآلية التعامل مع الإخلال أو الاعتراض. وكلما اتعملت المراجعة في مرحلة مبكرة، كانت تكلفة التصحيح أقل، وكانت الإدارة أقدر على اختيار البديل المناسب وهي فاهمة تبعاته القانونية والتجارية."
    )
    text = text + fallback
    text = _fit_linkedin_char_limit(text, api_key=api_key, model=model, topic=topic, legal_sources=legal_sources)
    print(f"LinkedIn depth gate: fallback applied; final={_linkedin_word_count(text)} words / {len(text)} chars.")
    return text


def _linkedin_copy_similarity(left: str, right: str) -> float:
    """Detect copied five-word phrases even when one version is longer."""
    def words(value: str) -> list[str]:
        value = re.sub(r"#[\w\u0600-\u06FF]+", " ", str(value or ""), flags=re.UNICODE)
        value = re.sub(r"[\W_]+", " ", value, flags=re.UNICODE)
        return value.casefold().split()

    a, b = words(left), words(right)
    if min(len(a), len(b)) < 12:
        return 0.0
    def shingles(items: list[str]) -> set[tuple[str, ...]]:
        return {tuple(items[i:i + 5]) for i in range(max(0, len(items) - 4))}
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def _make_distinct_linkedin_post(*, config: dict, topic: str, legal_sources: str, facebook_post: str, linkedin_post: str) -> str:
    """Regenerate LinkedIn from a B2B angle when review returns Facebook-like copy."""
    similarity = _linkedin_copy_similarity(facebook_post, linkedin_post)
    if similarity < 0.58 and len(linkedin_post.strip()) >= 1200:
        return linkedin_post
    print(f"LinkedIn differentiation gate: triggered (FB/LI similarity={similarity:.2f}, LI chars={len(linkedin_post)}).")
    prompt = (
        "LINKEDIN MUST BE A DISTINCT PLATFORM ADAPTATION, NOT A REWRITE OF THE FACEBOOK CAPTION.\n"
        "Write a fresh standalone LinkedIn post in professional, natural Egyptian Arabic for company owners, management, HR, legal, compliance, and operations leaders.\n"
        "Use a different opening, structure, reasoning path, and practical example from Facebook.\n"
        "Focus on business exposure, decision-making, internal process, documents, accountability, and risk controls relevant to this topic.\n"
        "Do not reuse Facebook sentences or paragraph order. Do not address an individual as أنت/إنت/عندك.\n"
        "Keep legal claims limited to the provided source material; do not invent statutes, rulings, deadlines, or facts.\n"
        "Aim for 220-280 words and stay below 2600 characters, but prioritize useful, topic-specific analysis over padding. Return only the LinkedIn post.\n\n"
        f"TOPIC: {topic}\nLEGAL SOURCES: {legal_sources or 'none supplied'}\n"
        f"FACEBOOK COPY (meaning reference only; do not reuse wording):\n{facebook_post}\n\n"
        f"CURRENT LINKEDIN DRAFT TO REPLACE:\n{linkedin_post}"
    )
    generated = _diverse_generate_post(
        api_key=config.get("gemini_api_key", ""),
        model=config.get("gemini_model", ""),
        topic=topic,
        legal_sources=legal_sources,
        previous_context=prompt,
    )
    candidate = str(generated.get("post", "") or "").strip()
    if not candidate:
        raise RuntimeError("LinkedIn differentiation gate received an empty generated post.")
    candidate = _clean_linkedin_ellipsis(candidate)
    candidate_similarity = _linkedin_copy_similarity(facebook_post, candidate)
    if candidate_similarity >= 0.68:
        # One explicit second attempt, with a stronger instruction to change the
        # point of entry and analysis rather than merely lengthen the same caption.
        retry = prompt + (
            "\n\nSECOND ATTEMPT: The previous result was still too similar. "
            "Start from a company-level decision or operational consequence not used in Facebook. "
            "Change the opening and paragraph sequence completely. Avoid any sentence that resembles Facebook."
        )
        generated = _diverse_generate_post(
            api_key=config.get("gemini_api_key", ""),
            model=config.get("gemini_model", ""),
            topic=topic,
            legal_sources=legal_sources,
            previous_context=retry,
        )
        candidate = _clean_linkedin_ellipsis(str(generated.get("post", "") or "").strip())
        candidate_similarity = _linkedin_copy_similarity(facebook_post, candidate)
    if not candidate or candidate_similarity >= 0.68:
        raise RuntimeError(
            f"LinkedIn differentiation gate failed: similarity={candidate_similarity:.2f}; refusing to publish duplicated platform copy."
        )
    print(f"LinkedIn differentiation gate: PASS (FB/LI similarity={candidate_similarity:.2f}).")
    return candidate


def _capture_editorial_assets(*args, **kwargs):
    global _latest_editorial
    result = _original_prepare_editorial_assets(*args, **kwargs)
    config = kwargs.get("config") or {}
    topic = str(kwargs.get("topic", "") or "").strip()
    legal_sources = str(kwargs.get("legal_sources", "") or "").strip()
    result["linkedin_post"] = _make_distinct_linkedin_post(
        config=config,
        topic=topic,
        legal_sources=legal_sources,
        facebook_post=str(result.get("facebook_post", "") or ""),
        linkedin_post=str(result.get("linkedin_post", "") or ""),
    )
    result["linkedin_post"] = _strengthen_linkedin_post(
        result.get("linkedin_post", ""),
        api_key=config.get("gemini_api_key", ""),
        model=config.get("gemini_model", ""),
        topic=topic,
        legal_sources=legal_sources,
    )
    _latest_editorial = dict(result)
    _latest_editorial["legal_sources"] = legal_sources
    _latest_editorial.setdefault("similarity_score", "")
    _latest_editorial.setdefault("rewrite_applied", "NO")
    if "زاوية جديدة:" in topic:
        _latest_editorial["angle"] = topic.split("زاوية جديدة:", 1)[1].strip()
    try:
        service = create_service(config["service_account_info"])
        bank_rows = get_bank_rows(service, config["sheet_id"])
        previous_posts = [str(row.get("المحتوى", "") or "").strip() for row in bank_rows if str(row.get("المحتوى", "") or "").strip()]
        candidate = str(result.get("facebook_post", "") or "").strip()
        if not candidate or not previous_posts:
            return result
        threshold = 0.72
        score, match = highest_similarity(candidate, previous_posts, threshold)
        _latest_editorial["similarity_score"] = f"{score:.4f}"
        if score < threshold:
            print(f"Similarity gate: PASS ({score:.2f} < {threshold:.2f}).")
            return result
        print(f"Similarity gate: REWRITE requested ({score:.2f} >= {threshold:.2f}).")
        context = build_previous_context(bank_rows, limit=8)
        context += (
            "\n\nPRE-PUBLICATION SIMILARITY WARNING. Rewrite the post from scratch while preserving the legal meaning. "
            "Use a materially different hook, sentence rhythm, ordering of ideas, examples, and CTA. "
            "Do not reuse distinctive phrases from previous posts. "
            f"The closest previous post begins: {match[:350]}"
        )
        try:
            rewritten = _diverse_generate_post(api_key=config["gemini_api_key"], model=config["gemini_model"], topic=topic, legal_sources=legal_sources, previous_context=context)
            rewritten_post = str(rewritten.get("post", "") or "").strip()
            if not rewritten_post:
                print("Similarity gate: rewrite returned empty content; publishing original.")
                return result
            score_after, _ = highest_similarity(rewritten_post, previous_posts, threshold)
            if score_after < threshold:
                print(f"Similarity gate: REWRITE PASS ({score_after:.2f} < {threshold:.2f}).")
                refreshed = _original_prepare_editorial_assets(config=config, topic=topic, facebook_post=rewritten_post, legal_sources=legal_sources)
                refreshed["linkedin_post"] = _strengthen_linkedin_post(
                    refreshed.get("linkedin_post", ""),
                    api_key=config.get("gemini_api_key", ""),
                    model=config.get("gemini_model", ""),
                    topic=topic,
                    legal_sources=legal_sources,
                )
                refreshed["similarity_score"] = f"{score_after:.4f}"
                refreshed["rewrite_applied"] = "YES"
                _latest_editorial = dict(refreshed)
                _latest_editorial["legal_sources"] = legal_sources
                _latest_editorial["angle"] = topic.split("زاوية جديدة:", 1)[1].strip() if "زاوية جديدة:" in topic else ""
                return refreshed
            print(f"Similarity gate: rewrite still similar ({score_after:.2f} >= {threshold:.2f}); publishing original as required by continuous-publishing policy.")
            return result
        except Exception as rewrite_exc:
            print(f"Similarity gate rewrite unavailable; publishing original as required by continuous-publishing policy: {rewrite_exc}")
            return result
    except Exception as exc:
        print(f"Similarity gate unavailable; preserving publication flow: {exc}")
        return result


def _capture_publication_analytics(service, spreadsheet_id: str, **data: str) -> None:
    enriched = dict(data)
    enriched.setdefault("similarity_score", str(_latest_editorial.get("similarity_score", "")))
    enriched.setdefault("rewrite_applied", str(_latest_editorial.get("rewrite_applied", "NO")))
    enriched.setdefault("legal_sources", str(_latest_editorial.get("legal_sources", "")))
    enriched.setdefault("angle", str(_latest_editorial.get("angle", "")))
    try:
        _original_log_publication(service, spreadsheet_id, **enriched)
    except Exception as exc:
        print(f"Analytics logging failed (non-blocking): {exc}")


def _single_telegram_notify(text: str) -> None:
    compact = str(text or "").strip()
    try:
        if compact.startswith(("🟡", "🟠", "🚨", "❌")):
            send_single_status_message(text=compact)
            return
        if compact.startswith("✅"):
            marker = "الموضوع:"
            topic = compact.split(marker, 1)[1].split("\n", 1)[0].strip() if marker in compact else "غير متاح"
            post = str(_latest_editorial.get("facebook_post", "")).strip()
            published_links = re.findall(r"https?://[^\s<>()]+", compact)
            published_links = [url.rstrip(".,؛،") for url in published_links]
            link_report = (
                "روابط المنشورات المؤكدة:\n" + "\n".join(published_links)
                if published_links else "لم تُرفق روابط النشر في إشعار النجاح."
            )
            if post:
                send_single_publication_message(
                    topic=topic,
                    post=post,
                    legal_sources=str(_latest_editorial.get("legal_sources", "")),
                    status_text="تم التحقق من النشر على فيسبوك ولينكدإن.\n" + link_report,
                )
            else:
                send_single_status_message(text=compact)
            return
        send_single_status_message(text=compact)
    except Exception as exc:
        print(f"Telegram notification failed (non-blocking): {exc}")


def _linkedin_interaction_diagnostic(**kwargs) -> None:
    topic = str(kwargs.get("topic", "") or "").strip()
    post_urn = str(kwargs.get("post_urn", "") or "").strip()
    comment = kwargs.get("comment") or {}
    like = kwargs.get("like") or {}
    print("LinkedIn interaction diagnostic:")
    print(f"  topic={topic}")
    print(f"  post_urn={post_urn}")
    print(f"  comment_status={comment.get('status', '')} | http={comment.get('http_status', '')} | error={comment.get('error', '')}")
    print(f"  post_like_status={like.get('status', '')} | http={like.get('http_status', '')} | error={like.get('error', '')}")


def _smart_target_datetime(row: dict[str, str]):
    target_date = parse_date(row.get("تاريخ النشر", ""))
    target_time = parse_time(row.get("ساعة النشر", ""))
    if target_date is None or target_time is None:
        return None
    cairo_now = now_cairo()
    return datetime(target_date.year, target_date.month, target_date.day, target_time.hour, target_time.minute, 0, tzinfo=cairo_now.tzinfo)


def _smart_is_due(row: dict[str, str], current) -> bool:
    """
    A row is due whenever its scheduled Cairo time has passed and it has not
    been successfully published or explicitly cancelled.

    PROCESSING is treated as recoverable after 30 minutes so an interrupted
    run cannot strand the daily slot forever. Recent PROCESSING rows are kept
    untouched to avoid duplicate publication during a live/overlapping run.
    """
    status = str(row.get("الحالة", "READY")).strip().upper()
    # FAILED rows use a separate cooldown/round-robin recovery lane. Keeping
    # them out of ordinary due selection prevents one early failed row from
    # monopolizing every scheduled run and starving READY content.
    if status in {"PUBLISHED", "CANCELLED", "FAILED", "PARTIAL_FAILED"}:
        return False

    target = _smart_target_datetime(row)
    if target is None or current < target:
        return False

    # Recover a missed scheduled slot instead of silently losing that day's post.
    # The workflow runs every 15 minutes, but queue delays/outages can exceed one
    # cycle. Allow a bounded 48-hour recovery window; terminal PUBLISHED/CANCELLED
    # rows are excluded above, so this does not replay successful publications.
    age = current - target
    if age > timedelta(hours=48):
        print(
            "Skipping stale scheduled row outside the 48-hour recovery window: "
            f"ID={row.get('ID', '')}, scheduled={target.isoformat()}, "
            f"now={current.isoformat()}. Reschedule it explicitly to publish."
        )
        return False

    if status == "PROCESSING":
        last_run_raw = str(row.get("وقت آخر تشغيل", "") or "").strip()
        try:
            last_run = datetime.fromisoformat(last_run_raw.replace("Z", "+00:00")) if last_run_raw else None
        except ValueError:
            last_run = None
        if last_run is not None:
            if last_run.tzinfo is None:
                last_run = last_run.replace(tzinfo=current.tzinfo)
            return current - last_run >= timedelta(minutes=30)
        # If the timestamp is malformed/missing, recover only after the slot
        # itself has been overdue for at least 30 minutes.
        return current - target >= timedelta(minutes=30)

    # READY/FAILED/PARTIAL_FAILED/blank and other non-terminal states remain
    # retryable. This is deliberate: component failures must not strand a post.
    return True


def _due_diagnostics(rows: list[dict[str, str]], current) -> None:
    status_counts: dict[str, int] = {}
    overdue = 0
    for row in rows:
        status = str(row.get("الحالة", "")).strip().upper() or "<BLANK>"
        status_counts[status] = status_counts.get(status, 0) + 1
        target = _smart_target_datetime(row)
        if target is not None and target <= current and status not in {"PUBLISHED", "CANCELLED"}:
            overdue += 1
    print(f"Due diagnostics: overdue_unpublished={overdue}; statuses={status_counts}")


def _recover_stale_processing_rows(*, service, spreadsheet_id: str, sheet_name: str, rows: list[dict[str, str]], current) -> int:
    """
    Recover rows stranded in PROCESSING after a crashed/interrupted publisher run.
    A live run should not be touched; only PROCESSING rows older than 30 minutes
    and already past their scheduled time are returned to READY.
    """
    recovered = 0
    stale_after = timedelta(minutes=30)
    for row_number, row in enumerate(rows, start=2):
        if str(row.get("الحالة", "")).strip().upper() != "PROCESSING":
            continue
        target = _smart_target_datetime(row)
        if target is None or current < target:
            continue
        last_run_raw = str(row.get("وقت آخر تشغيل", "") or "").strip()
        try:
            last_run = datetime.fromisoformat(last_run_raw.replace("Z", "+00:00")) if last_run_raw else None
        except ValueError:
            last_run = None
        if last_run is None:
            # Unknown processing age is safer to leave untouched than to duplicate-publish.
            continue
        if last_run.tzinfo is None:
            last_run = last_run.replace(tzinfo=current.tzinfo)
        if current - last_run < stale_after:
            continue
        update_row(service, spreadsheet_id, sheet_name, row_number, {
            "الحالة": "READY",
            "آخر خطأ": "Recovered stale PROCESSING row after interrupted publisher run.",
        })
        print(f"Publisher recovery: row {row_number} PROCESSING for {current - last_run}; reset to READY.")
        row["الحالة"] = "READY"
        recovered += 1
    return recovered


def _force_republish_today(*, service, config, sheet_name: str, rows: list[dict[str, str]], current) -> tuple[int, dict[str, str]] | None:
    """Explicit emergency recovery: reopen today's latest social row for a real republish.

    This is only enabled by the emergency workflow flag. Existing platform IDs are
    deleted first when possible, then the local state is cleared so stale Sheet state
    cannot suppress a real publication.
    """
    if os.getenv("KHYRAT_FORCE_REPUBLISH", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return None

    candidates = []
    for row_number, row in enumerate(rows, start=2):
        if parse_date(row.get("تاريخ النشر", "")) != current.date():
            continue
        status = str(row.get("الحالة", "")).strip().upper()
        if status in {"CANCELLED"}:
            continue
        if not str(row.get("الموضوع", "")).strip() and not str(row.get("المحتوى", "")).strip():
            continue
        candidates.append((row_number, row))
    if not candidates:
        print("FORCE_REPUBLISH: no usable row for today.")
        return None

    row_number, row = candidates[-1]
    old_fb = str(row.get("Facebook Post ID", "") or "").strip()
    old_li = str(row.get("LinkedIn Post ID", "") or "").strip()
    print(f"FORCE_REPUBLISH: reopening row={row_number} ID={row.get('ID', '')} | old_fb={old_fb or '-'} | old_li={old_li or '-'}")

    if old_fb:
        try:
            production_main.delete_facebook_post(
                post_id=old_fb,
                page_access_token=config["facebook_page_access_token"],
                graph_version=config["facebook_graph_version"],
            )
            print(f"FORCE_REPUBLISH: deleted old Facebook post {old_fb}")
        except Exception as exc:
            if "404" not in str(exc):
                print(f"FORCE_REPUBLISH: Facebook old post could not be deleted; aborting to avoid a duplicate: {exc}")
                return None
            print(f"FORCE_REPUBLISH: old Facebook post {old_fb} is already absent.")

    if old_li:
        try:
            production_main.delete_linkedin_post(
                token=config["linkedin_access_token"],
                post_urn=old_li,
            )
            print(f"FORCE_REPUBLISH: deleted old LinkedIn post {old_li}")
        except Exception as exc:
            if "404" not in str(exc):
                print(f"FORCE_REPUBLISH: LinkedIn old post could not be deleted; aborting to avoid a duplicate: {exc}")
                return None
            print(f"FORCE_REPUBLISH: old LinkedIn post {old_li} is already absent.")

    update_row(service, config["sheet_id"], sheet_name, row_number, {
        "الحالة": "READY",
        "Facebook Status": "",
        "Facebook Post ID": "",
        "LinkedIn Status": "",
        "LinkedIn Post ID": "",
        "Facebook Comment Status": "",
        "Facebook Reaction Status": "",
        "LinkedIn Comment Status": "",
        "LinkedIn Reaction Status": "",
        "Reel Status": "",
        "Reel Script": "",
        "Reel File": "",
        "Reel Run ID": "",
        "Reel Approval": "",
        "Reel Review": "",
        "Reel Last Error": "",
        "آخر خطأ": "Emergency republish: previous social publication state was treated as unverified and reopened.",
        "وقت آخر تشغيل": current.isoformat(),
    })
    row["الحالة"] = "READY"
    row["Facebook Status"] = ""
    row["Facebook Post ID"] = ""
    row["LinkedIn Status"] = ""
    row["LinkedIn Post ID"] = ""
    print(f"FORCE_REPUBLISH: row={row_number} reset to READY and will be published now.")
    return row_number, row


REEL_SOURCE_PATH = Path("generated/reel_source.json")

def _write_reel_source_context(*, service, config, sheet_name: str, row_number: int) -> None:
    """Persist the exact row successfully published by the core worker."""
    REEL_SOURCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        values = get_values(service, config["sheet_id"], config["sheet_range"])
        rows = [row_to_dict(row) for row in values[1:]]
        index = row_number - 2
        if index < 0 or index >= len(rows):
            raise RuntimeError(f"Published row {row_number} is outside the current Sheet range.")
        row = rows[index]
        fb = str(row.get("Facebook Status", "") or "").strip().upper()
        li = str(row.get("LinkedIn Status", "") or "").strip().upper()
        if fb != "PUBLISHED" and li != "PUBLISHED":
            REEL_SOURCE_PATH.unlink(missing_ok=True)
            print(f"Reel source not created: row {row_number} has no successful social publication.")
            return
        if production_main._is_bad_published_image(row):
            REEL_SOURCE_PATH.unlink(missing_ok=True)
            print(f"Reel source blocked: row {row_number} has no verified topic-specific image.")
            return
        topic = str(row.get("الموضوع", "") or "").strip()
        post = str(row.get("المحتوى", "") or "").strip()
        if not production_main._topic_post_aligned(topic, post):
            REEL_SOURCE_PATH.unlink(missing_ok=True)
            print(
                f"Reel source blocked: row {row_number} was published but its topic and copy "
                "do not describe the same legal subject; no Reel source was handed downstream."
            )
            return
        payload = {
            "row_number": row_number,
            "source_id": str(row.get("ID", "") or ""),
            "topic": topic,
            "post": post,
            "facebook_post_id": str(row.get("Facebook Post ID", "") or ""),
            "linkedin_post_id": str(row.get("LinkedIn Post ID", "") or ""),
            "published_status": str(row.get("الحالة", "") or ""),
            "created_at": now_cairo().isoformat(),
        }
        REEL_SOURCE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Reel source locked to published row {row_number} (ID={payload['source_id']}).")
    except Exception as exc:
        REEL_SOURCE_PATH.unlink(missing_ok=True)
        print(f"Reel source context unavailable; downstream Reel will not guess another row: {exc}")


def _new_social_post_ids(before_row: dict, after_row: dict) -> set[str]:
    """Return only platform post IDs created by this processing attempt."""
    before = {
        str(before_row.get("Facebook Post ID", "") or "").strip(),
        str(before_row.get("LinkedIn Post ID", "") or "").strip(),
    } - {""}
    after = {
        str(after_row.get("Facebook Post ID", "") or "").strip(),
        str(after_row.get("LinkedIn Post ID", "") or "").strip(),
    } - {""}
    return after - before


def _catch_up_row_failure(before_row: dict, after_row: dict) -> str:
    """Detect failures swallowed by process_row's notification-and-return handler."""
    status = str(after_row.get("الحالة", "") or "").strip().upper()
    new_ids = _new_social_post_ids(before_row, after_row)
    last_error = str(after_row.get("آخر خطأ", "") or "").strip()
    if status in {"FAILED", "PARTIAL_FAILED"}:
        return last_error or f"Row finished in {status} without a clean publication."
    if not new_ids:
        return last_error or "process_row returned without a newly confirmed Facebook/LinkedIn post ID."
    return ""


def _smart_main() -> None:
    print("=" * 70)
    print("KHYRAT LEGAL CONTENT ENGINE - V2 SMART SOCIAL PIPELINE")
    print("=" * 70)
    current = now_cairo()
    REEL_SOURCE_PATH.unlink(missing_ok=True)
    print(f"Current Cairo time: {current.isoformat()}")
    config = production_main.load_config()
    service = create_service(config["service_account_info"])
    sheet_name = sheet_name_from_range(config["sheet_range"])
    ensure_headers(service, config["sheet_id"], sheet_name)
    values = get_values(service, config["sheet_id"], config["sheet_range"])
    if not values:
        print("No rows found.")
        return
    try:
        prepared = recycle_month_if_needed(service=service, spreadsheet_id=config["sheet_id"], sheet_name=sheet_name, current=current.date())
        print(f"Monthly planner: reconciled current month; changes={prepared}.")
        values = get_values(service, config["sheet_id"], config["sheet_range"])
    except Exception as planner_exc:
        print(f"Monthly planner unavailable; preserving publishing flow: {planner_exc}")
    rows = [row_to_dict(row) for row in values[1:]]

    force_republish_row = _force_republish_today(
        service=service,
        config=config,
        sheet_name=sheet_name,
        rows=rows,
        current=current,
    )
    if force_republish_row:
        values = get_values(service, config["sheet_id"], config["sheet_range"])
        rows = [row_to_dict(row) for row in values[1:]]

    # Repair an impossible state left by an interrupted/legacy run:
    # a today's row marked PUBLISHED without either real social post ID is not
    # a successful publication. Reset it to READY so the normal publisher can
    # create the post exactly once. A published row with a bad/missing image is
    # instead routed through the existing image-repair path.
    state_repaired = False
    for row_number, row in enumerate(rows, start=2):
        try:
            if parse_date(row.get("تاريخ النشر", "")) != current.date():
                continue
        except Exception:
            continue
        status = str(row.get("الحالة", "")).strip().upper()
        if status != "PUBLISHED":
            continue
        fb_id = str(row.get("Facebook Post ID", "") or "").strip()
        li_id = str(row.get("LinkedIn Post ID", "") or "").strip()
        if not fb_id and not li_id:
            print(f"Publication state repair: row={row_number} ID={row.get('ID','')} is PUBLISHED with no Facebook/LinkedIn post ID; resetting to READY.")
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "الحالة": "READY",
                "Facebook Status": "",
                "Facebook Post ID": "",
                "LinkedIn Status": "",
                "LinkedIn Post ID": "",
                "Blogger Status": "",
                "Blogger Post ID": "",
                "Blogger URL": "",
                "Blogger Last Error": "",
                "Reel Status": "",
                "Reel Script": "",
                "Reel File": "",
                "Reel Run ID": "",
                "Reel Approval": "",
                "Reel Review": "",
                "Reel Last Error": "",
                "وقت آخر تشغيل": "",
                "آخر خطأ": "Repaired invalid PUBLISHED state: no real social post ID existed.",
            })
            row["الحالة"] = "READY"
            row["Facebook Status"] = ""
            row["Facebook Post ID"] = ""
            row["LinkedIn Status"] = ""
            row["LinkedIn Post ID"] = ""
            state_repaired = True
        elif production_main._is_bad_published_image(row):
            print(f"Publication image repair queued: row={row_number} ID={row.get('ID','')} has published social IDs but invalid/missing image state.")
            # Keep the row PUBLISHED; process_row has a dedicated, duplicate-safe
            # replacement path that deletes the old social posts only after a
            # new topic-matched image has been generated.
            state_repaired = True

    if state_repaired:
        values = get_values(service, config["sheet_id"], config["sheet_range"])
        rows = [row_to_dict(row) for row in values[1:]]

    recovered = _recover_stale_processing_rows(
        service=service,
        spreadsheet_id=config["sheet_id"],
        sheet_name=sheet_name,
        rows=rows,
        current=current,
    )
    if recovered:
        values = get_values(service, config["sheet_id"], config["sheet_range"])
        rows = [row_to_dict(row) for row in values[1:]]
    repair_bad_images_first = os.getenv("KHYRAT_REPAIR_BAD_PUBLISHED_IMAGES_FIRST", "").strip().lower() in {"1", "true", "yes", "on"}
    if repair_bad_images_first:
        image_repairs = [
            (i, r) for i, r in enumerate(rows, start=2)
            if str(r.get("الحالة", "")).strip().upper() in {"PUBLISHED", "PARTIAL_FAILED"}
            and production_main._is_bad_published_image(r)
            and (str(r.get("Facebook Post ID", "")).strip() or str(r.get("LinkedIn Post ID", "")).strip())
        ]
        image_repairs.sort(
            key=lambda item: (
                parse_date(item[1].get("تاريخ النشر", "")) == current.date(),
                item[0],
            ),
            reverse=True,
        )
        candidates = [image_repairs[0]] if image_repairs else []
        print(
            f"REPAIR_BAD_PUBLISHED_IMAGES_FIRST: selected row={candidates[0][0]}."
            if candidates else "REPAIR_BAD_PUBLISHED_IMAGES_FIRST: no published invalid-image row found; no new post will be forced."
        )
    else:
        candidates = [(i, r) for i, r in enumerate(rows, start=2) if _smart_is_due(r, current)]
        if not candidates:
            failed_candidates = [
                (i, r) for i, r in enumerate(rows, start=2)
                if production_main._failed_retry(r, current)
            ]
            # One failed row per scheduled cycle, oldest attempt first. The
            # per-row processor persists its counter and retries next cycle.
            failed_candidates.sort(key=lambda item: str(item[1].get("وقت آخر تشغيل", "") or ""))
            candidates = failed_candidates[:1]
            if candidates:
                print(
                    "RECOVERY_QUEUE: selected least-recently-attempted failed row "
                    f"{candidates[0][0]} after cooldown; other rows remain queued."
                )
    if force_republish_row:
        candidates = [force_republish_row]
        print(f"FORCE_REPUBLISH: bypassing schedule gate for row {force_republish_row[0]}.")
    if not candidates:
        # A published row with a known bad image must still enter process_row so
        # the existing image-repair path can replace the image without changing
        # the published text or creating an extra publication.
        image_repairs = [
            (i, r) for i, r in enumerate(rows, start=2)
            if str(r.get("الحالة", "")).strip().upper() == "PUBLISHED"
            and parse_date(r.get("تاريخ النشر", "")) == current.date()
            and production_main._is_bad_published_image(r)
            and (str(r.get("Facebook Post ID", "")).strip() or str(r.get("LinkedIn Post ID", "")).strip())
        ]
        if image_repairs:
            candidates = [image_repairs[-1]]
            print(f"Today's published image repair selected: row={candidates[0][0]}.")
    force_due = os.getenv("KHYRAT_FORCE_DUE", "").strip().lower() in {"1", "true", "yes", "on"}
    force_next_ready = os.getenv("KHYRAT_FORCE_NEXT_READY", "").strip().lower() in {"1", "true", "yes", "on"}
    force_legal_source_retry = os.getenv("KHYRAT_FORCE_LEGAL_SOURCE_RETRY", "").strip().lower() in {"1", "true", "yes", "on"}
    if force_next_ready and (not candidates or force_legal_source_retry):
        # The dedicated legal-source marker overrides the ordinary due queue
        # and selects only the repaired termination-of-service row. It never
        # lets an unrelated due failure steal this one-row recovery run.
        forced_ready = []
        for row_number, candidate_row in enumerate(rows, start=2):
            status = str(candidate_row.get("الحالة", "")).strip().upper()
            topic = str(candidate_row.get("الموضوع", "") or "").strip()
            if force_legal_source_retry:
                failure_class = str(candidate_row.get("Recovery Failure Class", "") or "").strip().upper()
                last_error = str(candidate_row.get("آخر خطأ", "") or "").strip().upper()
                source_failure = (
                    failure_class in {"LEGAL_EVIDENCE", "UNKNOWN"}
                    or "LEGAL_SOURCE_GATE_BLOCKED" in last_error
                    or "LEGAL_CITATION_GATE_BLOCKED" in last_error
                )
                if status not in {"FAILED", "PARTIAL_FAILED"} or not source_failure:
                    continue
                if "انتهاء الخدمة" not in topic and "انتهاء الخدمه" not in topic:
                    continue
            elif status not in {"READY", "FAILED", "PARTIAL_FAILED"}:
                continue
            if not topic:
                continue
            target = _smart_target_datetime(candidate_row)
            forced_ready.append((row_number, candidate_row, target))
        forced_ready.sort(
            key=lambda item: (
                item[2] is None,
                item[2] or current,
                item[0],
            )
        )
        if forced_ready:
            row_number, candidate_row, target = forced_ready[0]
            candidates = [(row_number, candidate_row)]
            print(
                "FORCE_NEXT_READY enabled by explicit manual run: processing exactly one "
                f"eligible row; legal_source_only={force_legal_source_retry}; row={row_number}, "
                f"ID={candidate_row.get('ID', '')}, scheduled={target.isoformat() if target else 'unscheduled'}."
            )
        elif force_legal_source_retry:
            candidates = []
            print("FORCE_NEXT_READY enabled, but the termination-of-service legal-source row is not eligible.")
        else:
            print("FORCE_NEXT_READY enabled, but no eligible READY/FAILED row exists.")
    reel_recovery_row = None
    if not candidates and force_due:
        forced = []
        for row_number, row in enumerate(rows, start=2):
            status = str(row.get("الحالة", "")).strip().upper()
            publish_date = parse_date(row.get("تاريخ النشر", ""))
            if publish_date == current.date() and status in {"READY", "FAILED", "PARTIAL_FAILED"} and str(row.get("المحتوى", "")).strip() == "":
                forced.append((row_number, row))
            elif publish_date == current.date() and status == "PUBLISHED" and production_main._is_bad_published_image(row):
                forced.append((row_number, row))
        if forced:
            candidates = forced
            print(f"FORCE_DUE enabled: selected today's scheduled row {forced[0][0]} for immediate recovery execution.")
        if not candidates:
            reel_candidates = []
            for row_number, row in enumerate(rows, start=2):
                publish_date = parse_date(row.get("تاريخ النشر", ""))
                status = str(row.get("الحالة", "")).strip().upper()
                reel_status = str(row.get("Reel Status", "")).strip().upper()
                fb_ok = str(row.get("Facebook Status", "")).strip().upper() == "PUBLISHED"
                li_ok = str(row.get("LinkedIn Status", "")).strip().upper() == "PUBLISHED"
                if publish_date == current.date() and status == "PUBLISHED" and reel_status not in {"PUBLISHED", "APPROVED", "REVIEW", "GENERATING"} and (fb_ok or li_ok) and str(row.get("المحتوى", "")).strip():
                    reel_candidates.append((row_number, row))
            if reel_candidates:
                reel_recovery_row = reel_candidates[-1]
                print(f"FORCE_DUE Reel recovery: locked to today's already-published row {reel_recovery_row[0]} (ID={reel_recovery_row[1].get('ID', '')}). No social republish will occur.")
    if not candidates and reel_recovery_row:
        _write_reel_source_context(service=service, config=config, sheet_name=sheet_name, row_number=reel_recovery_row[0])
        return
    if not candidates:
        _due_diagnostics(rows, current)
        nearest = []
        for row_number, candidate_row in enumerate(rows, start=2):
            status = str(candidate_row.get("الحالة", "")).strip().upper()
            if status not in {"READY", "FAILED", "PARTIAL_FAILED"}:
                continue
            target_date = parse_date(candidate_row.get("تاريخ النشر", ""))
            target_time = parse_time(candidate_row.get("ساعة النشر", ""))
            if target_date is None or target_time is None:
                continue
            target = current.replace(year=target_date.year, month=target_date.month, day=target_date.day, hour=target_time.hour, minute=target_time.minute, second=0, microsecond=0)
            nearest.append((abs((current - target).total_seconds()), row_number, target_date.isoformat(), target_time.strftime("%H:%M"), status, candidate_row.get("ID", "")))
        nearest.sort(key=lambda x: x[0])
        today_rows = []
        for row_number, candidate_row in enumerate(rows, start=2):
            if parse_date(candidate_row.get("تاريخ النشر", "")) == current.date():
                today_rows.append({
                    "row": row_number,
                    "id": candidate_row.get("ID", ""),
                    "status": candidate_row.get("الحالة", ""),
                    "time": candidate_row.get("ساعة النشر", ""),
                    "fb": candidate_row.get("Facebook Status", ""),
                    "li": candidate_row.get("LinkedIn Status", ""),
                    "blogger": candidate_row.get("Blogger Status", ""),
                    "reel": candidate_row.get("Reel Status", ""),
                    "last_run": candidate_row.get("وقت آخر تشغيل", ""),
                })
        print("Nearest READY slots: " + repr(nearest[:5]))
        print("Today's rows: " + repr(today_rows))
        print("No due rows found.")
        return
    history = get_bank_rows(service, config["sheet_id"])
    catch_up_all_due = os.getenv("KHYRAT_CATCH_UP_ALL_DUE", "true").strip().lower() in {"1", "true", "yes", "on"}

    if force_republish_row:
        # Explicit republish is a single-row recovery operation; never combine it
        # with the catch-up queue.
        selected_rows = [force_republish_row]
    elif catch_up_all_due:
        # Drain every eligible overdue row in chronological order. Each row is
        # isolated so a legal-review failure, image issue, or platform outage on
        # one item cannot strand the remaining queue.
        selected_rows = sorted(
            candidates,
            key=lambda item: (
                _smart_target_datetime(item[1]) or current,
                item[0],
            ),
        )
        print(f"CATCH_UP_QUEUE: processing {len(selected_rows)} due rows independently.")
    else:
        selected = choose_due_row(candidates, history)
        selected_rows = [selected or candidates[0]]

    last_successful_row = None
    successful_social_rows = []
    failures = []
    for row_number, row in selected_rows:
        print(
            f"Decision engine: processing row {row_number} "
            f"ID={row.get('ID', '')} using historical topic/category/angle signals."
        )
        try:
            production_main.process_row(
                service=service,
                config=config,
                sheet_name=sheet_name,
                row_number=row_number,
                row=row,
                current=current,
            )
            # Re-read the row after processing; only a real social post ID counts
            # as a successful source for the downstream Reel review stage.
            refreshed = get_values(service, config["sheet_id"], config["sheet_range"])
            refreshed_rows = [row_to_dict(values) for values in refreshed[1:]]
            if 2 <= row_number <= len(refreshed_rows) + 1:
                refreshed_row = refreshed_rows[row_number - 2]
                new_post_ids = _new_social_post_ids(row, refreshed_row)
                if new_post_ids and not production_main._is_bad_published_image(refreshed_row):
                    last_successful_row = row_number
                    successful_social_rows.append(row_number)
                failure_reason = _catch_up_row_failure(row, refreshed_row)
                if failure_reason:
                    failures.append((row_number, failure_reason))
                    print(
                        f"CATCH_UP_ROW_FAILED: row={row_number}; "
                        f"status={str(refreshed_row.get('الحالة', '')).strip().upper()}; "
                        f"new_post_ids={len(new_post_ids)}; reason={failure_reason}"
                    )
            else:
                failure_reason = f"Processed row {row_number} was not present in the refreshed sheet response."
                failures.append((row_number, failure_reason))
                print(f"CATCH_UP_ROW_FAILED: row={row_number}; reason={failure_reason}")
        except Exception as row_exc:
            failures.append((row_number, str(row_exc)))
            print(f"CATCH_UP_ROW_FAILED: row={row_number}; continuing with remaining due rows: {row_exc}")

    if last_successful_row is not None:
        _write_reel_source_context(
            service=service,
            config=config,
            sheet_name=sheet_name,
            row_number=last_successful_row,
        )
    summary_line = (
        f"CATCH_UP_SUMMARY: attempted={len(selected_rows)} "
        f"row_failures={len(failures)} successful_social_sources={len(successful_social_rows)}."
    )
    print(summary_line)
    github_summary = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
    if github_summary:
        try:
            with Path(github_summary).open("a", encoding="utf-8") as summary_file:
                summary_file.write("## Khyrat publishing engine result\n\n")
                summary_file.write(f"- Attempted rows: {len(selected_rows)}\n")
                summary_file.write(f"- Row failures: {len(failures)}\n")
                summary_file.write(f"- Newly confirmed social sources: {len(successful_social_rows)}\n")
                for row_number, detail in failures:
                    summary_file.write(f"- Row {row_number} failed: {detail[:500]}\n")
        except OSError as summary_exc:
            print(f"GitHub step summary write failed (non-blocking): {summary_exc}")


production_main._prepare_editorial_assets = _capture_editorial_assets
production_main.log_publication = _capture_publication_analytics
production_main.notify = _single_telegram_notify
production_main.notify_linkedin_interaction = _linkedin_interaction_diagnostic
production_main._is_due = _smart_is_due

if __name__ == "__main__":
    _smart_main()
