from __future__ import annotations

import json
import hashlib
import os
import re
import traceback
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from analytics import log_publication
from comment_engine import generate_comments
from config import load_config
from content_planner import classify
from content_diversity import build_diversity_context
from content_system import choose_visual_concept, infer_audience_persona, record_fingerprint
from editorial_review import review_and_prepare
from facebook_publisher import FacebookPublishError, delete_post as delete_facebook_post, publish_photo
from gemini import generate_post, generate_image_scene_from_post, _deterministic_legal_scene, build_editorial_brief
from image_generator import ImageGenerationError, brand_published_image, create_legal_image, build_image_regeneration_brief, assert_image_not_duplicate, is_image_provider_blocked
from image_qa import ImageQAError, qa_image, summarize_qa
from legal_research import has_verified_legal_source, research_legal_topic, validate_legal_citations
from social_content import append_hashtags, append_facebook_engagement_cta, sanitize_social_copy, sanitize_topic, split_hashtags
from linkedin_publisher import LinkedInPublishError, delete_post as delete_linkedin_post, publish_to_linkedin, resolve_member_urn
from post_bank import add_published_post, build_previous_context, get_bank_rows
from sheets import create_service, ensure_headers, get_values, row_to_dict, update_row
from telegram_bot import notify, send_review_request
from utils import now_cairo, parse_date, parse_time, sheet_name_from_range
from recovery_engine import classify_failure, next_retry_at, log_event, is_stale_processing, retry_is_due, choose_fair_candidate, choose_priority_candidate, refresh_dashboard

GENERATED_DIR = Path("generated")

MAX_IMAGE_QA_ATTEMPTS = 6
IMAGE_QA_POLICY_VERSION = "CONCRETE_DEFECTS_ONLY_V3_PUBLIC_APPOINTMENT_V1"
IMAGE_QA_ATTEMPTS_PER_RUN = 3
IMAGE_PROVIDER_ROTATION = ["cloudflare", "gemini", "openverse", "wikimedia", "pixabay"]
if os.getenv("POLLINATIONS_API_KEY", "").strip():
    IMAGE_PROVIDER_ROTATION.append("pollinations")


def _image_provider_for_attempt(
    attempt_number: int,
) -> str:
    """Rotate only across configured external image providers with healthy quota circuits."""
    available = [provider for provider in IMAGE_PROVIDER_ROTATION if not is_image_provider_blocked(provider)]
    if not available:
        raise ImageGenerationError("IMAGE_PROVIDER_CIRCUIT_OPEN: no image provider is currently available.")
    index = (max(1, int(attempt_number)) - 1) % len(available)
    return available[index]

FACEBOOK_COMMENT_LIMIT = 7
LINKEDIN_COMMENT_LIMIT = 7
COMMENT_BACKFILL_LIMIT = 3
DRY_RUN = os.getenv("KHYRAT_DRY_RUN", "false").strip().lower() in {"1", "true", "yes", "on"}

def _keep_variable_comments_separate(editorial: dict) -> dict:
    """Keep variable comments separate; the engagement worker queues the fixed CTA event."""
    for key in ("facebook_comments", "linkedin_comments"):
        comments = [str(item or "").strip() for item in editorial.get(key, []) if str(item or "").strip()]
        # This queue is reserved for the variable 3–7 contextual comments.
        # Never replace one with the fixed Blogger CTA; the engagement worker
        # owns that separate, idempotent event.
        editorial[key] = comments[:7]
    return editorial



def github_raw_url(relative_path: str) -> str:
    repository = os.getenv("GITHUB_REPOSITORY", "").strip()
    branch = os.getenv("GITHUB_REF_NAME", "main").strip() or "main"
    if not repository:
        return ""
    return f"https://raw.githubusercontent.com/{repository}/{branch}/{relative_path.replace(chr(92), '/').lstrip('/')}"


def _legal_topic_family(value: str) -> str:
    """Return a conservative legal-domain label for topic/content alignment checks."""
    text = " ".join(str(value or "").casefold().split())
    families = [
        ("criminal", ("القانون الجنائي", "جنائي", "جريمة", "بلاغ", "محضر", "اتهام", "تصالح جنائي", "التنازل عن المحضر", "المتهم", "المجني عليه")),
        ("family", ("أحوال شخصية", "طلاق", "خلع", "نفقة", "حضانة", "رؤية", "زوج", "زوجة", "ميراث", "تركة")),
        ("employment", ("قانون العمل", "الوظيفة العامة", "وظيفة عامة", "موظف عام", "انتهاء خدمة الموظف العام", "فصل تعسفي", "أجر", "مرتب", "راتب", "إجازة", "استقالة", "النقل كجزاء", "النقل التأديبي")),
        ("companies", ("تأسيس شركة", "الشركات", "شركة", "شريك", "شراكة", "مساهم", "مجلس الإدارة", "جمعية عامة")),
        ("contracts", ("عقد", "العقود", "اتفاق", "تعاقد", "بند", "فسخ العقد", "إخلال بالتعاقد", "صياغة عقد")),
        ("rent", ("إيجار", "إيجارية", "مؤجر", "مستأجر", "إخلاء", "امتداد عقد الإيجار")),
        ("compensation", ("تعويض", "مسؤولية مدنية", "ضرر", "إصابة", "خطأ طبي")),
        ("payments", ("شيك", "إيصال أمانة", "مديونية", "مطالبة مالية", "سداد", "تحصيل دين")),
        ("public_utility", ("المرفق العام", "المرافق العامة", "المرفق الاقتصادي", "مرفق عام", "خدمة عامة")),
        ("privacy", ("تصوير دون إذن", "التصوير دون إذن", "انتهاك الخصوصية", "تسجيل دون إذن", "نشر الصور")),
    ]
    for family, terms in families:
        if any(term in text for term in terms):
            return family
    return "general"


def _contains_foreign_jurisdiction_law(value: str) -> bool:
    """Prevent Moroccan legal rules from being represented as Egyptian law."""
    text = str(value or "").casefold()
    text = re.sub(r"[إأآٱ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    markers = (
        "القانون المغربي", "القانون الجنائي المغربي", "مدونة الاسرة",
        "مدونه الاسره", "مدونة الشغل", "مدونه الشغل",
        "الظهير الشريف", "المملكة المغربية", "المملكه المغربيه",
        "محكمة النقض المغربية", "محكمه النقض المغربيه",
    )
    return any(
        re.sub(r"[إأآٱ]", "ا", marker).replace("ى", "ي").replace("ة", "ه") in text
        for marker in markers
    )


def _topic_post_aligned(topic: str, post: str) -> bool:
    """Fail closed when generated copy is generic or belongs to another legal subject."""
    topic_family = _legal_topic_family(topic)
    post_family = _legal_topic_family(post)
    if topic_family != "general":
        return post_family == topic_family

    normalize = lambda value: re.sub(r"[إأآٱ]", "ا", str(value or "").casefold()).replace("ى", "ي").replace("ة", "ه")
    stop = {
        "القانون", "قانون", "المصري", "المصرية", "مصر", "بشأن", "بخصوص",
        "موضوع", "حالة", "شرح", "علامات", "تحذيرية", "قبل", "بعد",
        "اتخاذ", "عملي", "عملية", "قائمة", "فحص", "جديدة", "زاوية",
        "مختلفة", "عن", "في", "من", "على", "الى", "إلى", "و", "او", "أو",
        "مع", "هل", "كيف", "متى",
    }
    topic_terms = {
        word for word in re.findall(r"[\u0621-\u064a]{3,}", normalize(topic))
        if word not in stop
    }
    post_terms = set(re.findall(r"[\u0621-\u064a]{3,}", normalize(post)))
    if not topic_terms:
        return False
    required = min(2, len(topic_terms))
    return len(topic_terms & post_terms) >= required


def _normalized_topic(value: str) -> str:
    chars = "".join(ch.lower() if ch.isalnum() or ch.isspace() else " " for ch in (value or ""))
    return " ".join(chars.split())


def _is_ancient_history_topic(topic: str) -> bool:
    value = str(topic or "").casefold()
    markers = (
        "الآثار", "الاثار", "الفراعنة", "فرعوني", "فرعونية", "مصر القديمة",
        "الحضارة المصرية القديمة", "تاريخ مصر القديم", "ancient egypt", "pharaoh",
        "pyramid", "hieroglyph", "antiquit", "archaeolog",
    )
    return any(marker in value for marker in markers)


def _has_pharaonic_visual_terms(description: str) -> bool:
    value = str(description or "").casefold()
    markers = (
        "pharaonic", "ancient egypt", "egyptian temple", "pyramid", "sphinx",
        "hieroglyph", "sarcophagus", "pharaoh", "ancient statue", "ancient costume",
        "archaeological ruin", "papyrus", "فرعوني", "فرعونية", "الأهرامات", "الاهرامات",
        "الهيروغليفية", "هيروغليفية", "الفرعون", "الفراعنة", "توت عنخ", "معبد فرعوني",
        "آثار مصر القديمة", "تمثال فرعوني",
    )
    return any(marker in value for marker in markers)


def _ensure_contemporary_visual_brief(
    *, topic: str, post: str, brief: str, api_key: str, model: str
) -> str:
    """Reject stale prompts and prefer deterministic briefs for known abstract legal angles."""
    deterministic_scene = _deterministic_legal_scene(topic, post)
    if deterministic_scene:
        return deterministic_scene
    if _is_ancient_history_topic(topic):
        return brief or generate_image_scene_from_post(api_key=api_key, model=model, post=post, topic=topic)
    candidate = str(brief or "").strip()
    if candidate and _has_pharaonic_visual_terms(candidate):
        print("Discarding stale pharaonic image brief for a contemporary legal topic.")
        candidate = ""
    if not candidate:
        candidate = generate_image_scene_from_post(api_key=api_key, model=model, post=post, topic=topic)
    if _has_pharaonic_visual_terms(candidate):
        raise ImageGenerationError(
            "Generated visual description still contains ancient-Egypt imagery for a modern legal topic."
        )
    return candidate


def _duplicate_score(topic: str, bank_rows: list[dict[str, str]]) -> tuple[float, str]:
    normalized = _normalized_topic(topic)
    best_score, best_topic = 0.0, ""
    for row in bank_rows:
        candidate = _normalized_topic(row.get("الموضوع", ""))
        if candidate:
            score = SequenceMatcher(None, normalized, candidate).ratio()
            if score > best_score:
                best_score, best_topic = score, row.get("الموضوع", "")
    return best_score, best_topic


def _publication_text_key(value: str) -> str:
    """Normalize a social post body for exact cross-row duplicate detection."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"https?://\S+", " ", text, flags=re.I)
    text = re.sub(r"#[\w\u0600-\u06FF_]+", " ", text)
    text = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", text)
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text, flags=re.UNICODE)
    return " ".join(text.casefold().split())


def _duplicate_publication_reason(*, service, config, sheet_name: str, row_number: int,
                                  row: dict[str, str], post: str,
                                  bank_rows: list[dict[str, str]]) -> str:
    """Fail closed on duplicate immutable IDs or already-published identical copy."""
    source_id = str(row.get("ID", "") or "").strip()
    try:
        values = get_values(service, config["sheet_id"], config["sheet_range"])
        sheet_rows = [(number, row_to_dict(raw)) for number, raw in enumerate(values[1:], start=2)]
    except Exception as exc:
        return f"uniqueness check could not read the live sheet ({type(exc).__name__}); publication held."

    if source_id:
        same_id = [
            (number, candidate) for number, candidate in sheet_rows
            if number != row_number and str(candidate.get("ID", "") or "").strip() == source_id
            and str(candidate.get("الحالة", "") or "").strip().upper() != "CANCELLED"
        ]
        if same_id:
            rows = ",".join(str(number) for number, _ in same_id)
            return f"duplicate immutable source ID {source_id!r} also appears on row(s) {rows}; resolve the source rows before publishing."

    body_key = _publication_text_key(post)
    if len(body_key) >= 160:
        for bank in bank_rows:
            bank_source = str(bank.get("Source Row ID", "") or "").strip()
            bank_key = _publication_text_key(str(bank.get("المحتوى", "") or ""))
            if source_id and bank_source == source_id:
                return f"source ID {source_id!r} already has a publication record in PostBank."
            if bank_key and bank_key == body_key:
                return f"identical normalized post body already exists in PostBank (source ID {bank_source or 'unknown'})."
        for number, candidate in sheet_rows:
            if number == row_number:
                continue
            if str(candidate.get("الحالة", "") or "").strip().upper() == "CANCELLED":
                continue
            candidate_key = _publication_text_key(str(candidate.get("المحتوى", "") or ""))
            if candidate_key and candidate_key == body_key:
                candidate_id = str(candidate.get("ID", "") or "").strip()
                return f"identical normalized post body already exists on sheet row {number} (source ID {candidate_id or 'unknown'})."
    return ""


def _linkedin_token_blocked(row: dict[str, str]) -> bool:
    """A rejected LinkedIn token is not a transient post failure; avoid a 15-minute retry loop."""
    linkedin_status = str(row.get("LinkedIn Status", "")).strip().upper()
    facebook_status = str(row.get("Facebook Status", "")).strip().upper()
    error = str(row.get("آخر خطأ", "")).upper()
    return linkedin_status == "BLOCKED_TOKEN" and facebook_status == "PUBLISHED" and ("401" in error or "TOKEN" in error or "USERINFO" in error)


def _is_blogger_only_trend_row(row: dict[str, str]) -> bool:
    """Trend-discovery rows are Blogger-only and must never enter social publishing."""
    source_id = str(row.get("ID", "") or "").strip().upper()
    schedule_type = str(row.get("نوع الجدولة", "") or "").strip().upper()
    source = str(row.get("مصدر المحتوى", "") or "").strip().upper()
    notes = str(row.get("ملاحظات", "") or "").strip().upper()
    return (
        source_id.startswith("EGTREND-")
        or schedule_type in {"EGYPT_TREND", "BLOGGER_TREND", "TREND_BLOGGER_ONLY"}
        or source in {"BLOGGER_TREND", "EGYPT_TREND", "BLOGGER_ONLY"}
        or "EGYPT_TREND_AUTO_DISCOVERY" in notes
        or "BLOGGER_ONLY_TREND" in notes
    )


def _is_due(row: dict[str, str], current) -> bool:
    # Social posts are sourced only from ordinary Google Sheets editorial rows.
    # Fail closed on trend markers found in any imported sheet field as well as
    # the canonical metadata columns; this protects rows with shifted headers.
    row_fingerprint = " ".join(str(value or "") for value in row.values()).upper()
    if (
        _is_blogger_only_trend_row(row)
        or "EGTREND-" in row_fingerprint
        or "EGYPT_TREND_AUTO_DISCOVERY" in row_fingerprint
        or "BLOGGER_ONLY_TREND" in row_fingerprint
        or "TREND_BLOGGER_ONLY" in row_fingerprint
    ):
        return False
    # New READY content always has priority. Failed rows are handled by the
    # separate cooldown/round-robin recovery lane below, never repeatedly
    # selected ahead of untouched scheduled content.
    status = str(row.get("الحالة", "READY")).strip().upper()
    if _linkedin_token_blocked(row) or status != "READY":
        return False
    target_date = parse_date(row.get("تاريخ النشر", ""))
    target_time = parse_time(row.get("ساعة النشر", ""))
    if target_date is None or target_time is None:
        return False
    target = current.replace(hour=target_time.hour, minute=target_time.minute, second=0, microsecond=0)
    return 0 <= (current - target).total_seconds() < 3600 and current.date() >= target_date


def _image_qa_attempt_count(row: dict[str, str]) -> int:
    try:
        return max(0, int(str(row.get("Image QA Attempt", "0") or "0").strip()))
    except (TypeError, ValueError):
        return 0


def _failed_retry(row: dict[str, str], current) -> bool:
    row_fingerprint = " ".join(str(value or "") for value in row.values()).upper()
    if (
        _is_blogger_only_trend_row(row)
        or "EGTREND-" in row_fingerprint
        or "EGYPT_TREND_AUTO_DISCOVERY" in row_fingerprint
        or "BLOGGER_ONLY_TREND" in row_fingerprint
        or "TREND_BLOGGER_ONLY" in row_fingerprint
    ):
        return False
    if _linkedin_token_blocked(row):
        return False
    status = str(row.get("الحالة", "")).strip().upper()
    error = str(row.get("آخر خطأ", "") or "").strip().upper()
    if error.startswith("IMAGE_QA_BLOCKED:") and _image_qa_attempt_count(row) >= MAX_IMAGE_QA_ATTEMPTS and not str(row.get("Recovery Strategy", "")).strip():
        print("Recovery policy will classify exhausted visual QA and choose a new strategy before retry.")
    if status not in {"FAILED", "PARTIAL_FAILED"} or not str(row.get("الموضوع", "")).strip():
        return False
    # One row gets one recovery attempt per scheduled cycle. A 12-minute
    # cooldown prevents the same failed row monopolizing every 15-minute run.
    last_run = str(row.get("وقت آخر تشغيل", "") or "").strip()
    if last_run and hasattr(current, "tzinfo"):
        try:
            from datetime import datetime
            previous = datetime.fromisoformat(last_run.replace("Z", "+00:00"))
            now = current
            if previous.tzinfo is None and now.tzinfo is not None:
                previous = previous.replace(tzinfo=now.tzinfo)
            elif previous.tzinfo is not None and now.tzinfo is None:
                now = now.replace(tzinfo=previous.tzinfo)
            if (now - previous).total_seconds() < 12 * 60:
                return False
        except (TypeError, ValueError):
            pass
    return retry_is_due(row, current)


def _is_permission_blocked(value) -> bool:
    if isinstance(value, dict):
        if int(value.get("http_status", 0) or 0) == 403:
            return True
        value = value.get("error", "")
    else:
        if int(getattr(value, "http_status", 0) or 0) == 403:
            return True
        value = getattr(value, "error", value)
    text = str(value or "").upper()
    return "HTTP 403" in text or "NOT ENOUGH PERMISSIONS" in text or "PARTNERAPISOCIALACTIONS.CREATE" in text or "PARTNERAPIREACTIONS.CREATE" in text


def _interaction_status(result, success_status: str, disabled_status: str) -> str:
    if isinstance(result, dict):
        status = result.get("status", "")
    else:
        status = getattr(result, "status", "")
    if status == success_status:
        return success_status
    return disabled_status if _is_permission_blocked(result) else "FAILED"


def _notify_review(row_number: int, row: dict[str, str], review_level: str, review_text: str, config) -> None:
    send_review_request(row_number=row_number, topic=row.get("الموضوع", ""), post=row.get("المحتوى", ""), reason=review_text, sheet_id=config["sheet_id"], status=review_level)


def _remove_facebook_page_link(post: str) -> str:
    """Remove the Facebook Page URL from post copy; page branding remains on the image."""
    text = str(post or "")
    text = re.sub(
        r"https?://(?:www\.)?facebook\.com/AskMahmoudNow/?(?:\?[^\s]*)?",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"(?im)^\s*صفحة\s*اسأل\s*محمود\s*:?\s*$", "", text)
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", text)
    return text.strip()


def _ensure_facebook_cta(post: str) -> str:
    text = _remove_facebook_page_link((post or "").strip())
    if not text:
        return text
    additions = []
    lowered = text.casefold()
    if not any(word in lowered for word in ("شارك", "ابعت", "ابعته", "شير")):
        additions.append("لو شايف إن المعلومة دي ممكن تفيد حد تعرفه، ابعتله المنشور بدل ما المعلومة توصله متأخر.")
    if not any(word in lowered for word in ("سؤالك", "استفسارك", "موقف مشابه", "التعليقات")):
        additions.append("ولو عندك موقف مشابه، اكتب سؤالك في التعليقات ونوضح لك الإطار القانوني العام للمسألة.")
    contact_cta = (
        "لو محتاج تقييم موقفك القانوني على وقائعك ومستنداتك، ما تعتمدش على المعلومة العامة وحدها.\n"
        "واتساب مباشر: https://wa.me/201022718375"
    ) if "wa.me/201022718375" not in text else ""
    addition_text = "\n\n".join(additions).strip()
    return text + (("\n\n" + addition_text) if addition_text else "") + (("\n\n" + contact_cta) if contact_cta else "")


def _linkedin_native_fallback(*, topic: str, source_post: str) -> str:
    """Create distinct professional LinkedIn copy when editorial AI is unavailable."""
    clean_topic = sanitize_topic(topic) or "المسألة القانونية المطروحة"
    source = sanitize_social_copy(source_post).strip()
    sentences = [part.strip() for part in re.split(r"(?<=[.!؟])\s+|\n+", source) if part.strip()]
    anchor = " ".join(sentences[:2]).strip()
    if len(anchor) > 520:
        anchor = anchor[:520].rsplit(" ", 1)[0].rstrip("،؛:") + "…"
    return (
        f"في التعامل العملي مع {clean_topic}، التحدي مش في معرفة القاعدة وحدها، لكن في تحديد أثرها على القرار قبل تنفيذه.\n\n"
        f"{anchor}\n\n"
        "بالنسبة لصاحب العمل أو المسؤول عن القرار، المهم هو ربط القاعدة بالوقائع الفعلية: ما الالتزام القائم؟ "
        "ما المستند الذي يثبت الموقف؟ ومن المسؤول عن الإجراء وتوقيته؟ اختلاف إجابة سؤال واحد من دول ممكن يغيّر "
        "تقييم المخاطر والخطوة المناسبة.\n\n"
        "عمليًا، راجع المستندات ذات الصلة وحدد الخيارات المتاحة وأثر كل خيار قبل اتخاذ قرار يصعب الرجوع عنه. "
        "والتقييم النهائي يظل مرتبطًا بالتفاصيل والمستندات والقواعد المنطبقة على الحالة، مش بعنوان الموضوع وحده."
    ).strip()

def _has_topic_matched_original_legal_text(topic: str, source_text: str) -> bool:
    """Accept substantive supplied legal text as a writing input when live research is down."""
    text = re.sub(r"https?://\S+", " ", str(source_text or ""))
    text = re.sub(r"(?is)<script.*?</script>|<style.*?</style>|<[^>]+>", " ", text)
    text = " ".join(text.split())
    if len(text) < 500:
        return False
    normalize = lambda value: re.sub(r"[إأآٱ]", "ا", str(value or "").casefold()).replace("ى", "ي").replace("ة", "ه")
    stop = {"القانون", "قانون", "المصري", "المصرية", "مصر", "بشأن", "بخصوص", "موضوع", "حالة", "شرح", "قبل", "بعد", "كيف", "متى", "في", "من", "على", "عن"}
    topic_terms = {word for word in re.findall(r"[\u0621-\u064a]{3,}", normalize(topic)) if word not in stop}
    source_terms = {word for word in re.findall(r"[\u0621-\u064a]{3,}", normalize(text))}
    return len(topic_terms & source_terms) >= 2


def _research_and_persist_legal_sources(*, topic: str, sheet_sources: str, service, config: dict, sheet_name: str, row_number: int) -> str:
    """Run one complete, topic-derived source discovery pass per scheduled cycle.

    Repeating the exact same 16+ queries three times inside one job does not
    recover a blocked search provider; it only burns the job timeout and delays
    every other queue row. The scheduler persists the failure and retries this
    row in a later cycle, while legal citation verification remains mandatory; secondary/public sources may support general context only.
    """
    try:
        legal_sources = research_legal_topic(topic, sheet_sources)
    except Exception as research_exc:
        print(f"Legal research pass failed for {topic!r}: {type(research_exc).__name__}: {research_exc}")
        return ""

    if _contains_foreign_jurisdiction_law(legal_sources):
        print(f"LEGAL JURISDICTION GATE: rejected non-Egyptian legal source material for topic={topic!r}.")
        return ""

    if not has_verified_legal_source(legal_sources):
        print(
            "LEGAL SOURCE RECOVERY DEFERRED: "
            f"topic={topic!r}; diagnostic=No retrieved topic-matched public source passed content verification. "
            "The failed row remains queued for a fresh scheduled recovery cycle."
        )
        return legal_sources

    # Persist only a packet containing retrieved, topic-matched public source text; precise legal citations remain subject to the separate primary/official citation gate.
    if legal_sources != sheet_sources:
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "المصادر القانونية": legal_sources[:12000],
            })
            print("Legal research: live verified source packet persisted to the queue.")
        except Exception as persist_exc:
            print(f"Legal research persistence unavailable; retaining verified in-memory source packet: {persist_exc}")
    return legal_sources


def _prepare_editorial_assets(*, config, topic: str, facebook_post: str, legal_sources: str) -> dict:
    comments = generate_comments(api_key=config["gemini_api_key"], model=config["gemini_model"], topic=topic, post=facebook_post, legal_sources=legal_sources)
    target_count = len(comments["facebook_comments"])
    reviewed = review_and_prepare(api_key=config["gemini_api_key"], model=config["gemini_model"], topic=topic, facebook_post=facebook_post, facebook_comments=comments["facebook_comments"][:5], linkedin_comments=comments["linkedin_comments"], legal_sources=legal_sources)
    # Enforce platform separation even when the editorial model returns the Facebook text.
    fb_compare = re.sub(r"\s+", " ", sanitize_social_copy(facebook_post)).strip().casefold()
    li_compare = re.sub(r"\s+", " ", sanitize_social_copy(str(reviewed.get("linkedin_post", "") or ""))).strip().casefold()
    similarity = SequenceMatcher(None, fb_compare, li_compare).ratio() if fb_compare and li_compare else 1.0
    if not li_compare or len(li_compare) < 900 or similarity >= 0.78:
        print(f"LinkedIn editorial copy failed platform-separation check (chars={len(li_compare)}, similarity={similarity:.2f}); using native fallback.")
        reviewed["linkedin_post"] = _linkedin_native_fallback(topic=topic, source_post=facebook_post)
    reviewed_fb = list(reviewed.get("facebook_comments", []))[:target_count]
    reviewed_li = list(reviewed.get("linkedin_comments", []))[:target_count]
    if len(reviewed_fb) < target_count:
        reviewed_fb.extend(comments["facebook_comments"][len(reviewed_fb):target_count])
    if len(reviewed_li) < target_count:
        reviewed_li.extend(comments["linkedin_comments"][len(reviewed_li):target_count])
    reviewed["facebook_comments"] = reviewed_fb[:target_count]
    reviewed["linkedin_comments"] = reviewed_li[:target_count]
    reviewed["facebook_post"] = _ensure_facebook_cta(reviewed["facebook_post"])

    # Shared social-content contract: both platforms always receive the same
    # topic-derived hashtag set while keeping their platform-specific body.
    reviewed["facebook_post"] = append_hashtags(sanitize_social_copy(reviewed["facebook_post"]), topic)
    linkedin_body, _ = split_hashtags(reviewed.get("linkedin_post", ""))
    reviewed["linkedin_post"] = append_hashtags(sanitize_social_copy(linkedin_body), topic)

    # Preserve the hashtag suffix when LinkedIn approaches its safe 2,900-char
    # publication ceiling; never hard-truncate the body mid-sentence.
    linkedin_post = reviewed["linkedin_post"]
    if len(linkedin_post) > 2900:
        body, tag_suffix = split_hashtags(linkedin_post)
        budget = 2900 - len(tag_suffix) - 2
        if budget < 2200:
            budget = 2200
        if len(body) > budget:
            body = body[:budget].rsplit(" ", 1)[0].rstrip()
        reviewed["linkedin_post"] = f"{body}\n\n{tag_suffix}".strip()

    # Hard legal-citation gate: inspect the final platform copy and generated
    # comments after every rewrite/fallback, immediately before returning assets.
    publication_text = "\n".join([
        str(reviewed.get("facebook_post", "")),
        str(reviewed.get("linkedin_post", "")),
        *[str(x) for x in reviewed.get("facebook_comments", [])],
        *[str(x) for x in reviewed.get("linkedin_comments", [])],
    ])
    citation_issues = validate_legal_citations(publication_text, legal_sources)
    if citation_issues:
        details = " | ".join(citation_issues)
        print(f"LEGAL CITATION GATE: BLOCK — {details}")
        raise RuntimeError("LEGAL_CITATION_GATE_BLOCKED: " + details)
    print("LEGAL CITATION GATE: PASS — no unsupported precise statutory/case references detected.")
    return reviewed


def _fallback_post(topic: str, legal_sources: str = "") -> str:
    topic = str(topic or "").strip()
    sources = str(legal_sources or "").strip()
    source_note = f"\n\nالمصادر القانونية المشار إليها: {sources}" if sources else ""
    return (
        f"معلومة قانونية مهمة عن: {topic}.\n\n"
        "القاعدة العامة لا تُفهم بمعزل عن الوقائع والمستندات والإجراءات القانونية الصحيحة. "
        "قبل اتخاذ أي إجراء، راجع صفة الأطراف، المستندات المتاحة، والآثار القانونية المحتملة، "
        "واطلب المشورة القانونية المتخصصة عند الحاجة."
        f"{source_note}"
    )

def _topic_aligned_recovery_post(topic: str, legal_sources: str = "") -> str:
    """Produce a conservative, topic-specific recovery draft after bounded model drift."""
    family = _legal_topic_family(topic)
    clean_topic = str(topic or "").strip()
    if family == "contracts" and any(term in clean_topic for term in ("العقد الإداري", "العقود الإدارية", "تمييز العقد الإداري")):
        return (
            f"{clean_topic}: كيف تقيّم الطبيعة القانونية للعقد قبل اتخاذ أي إجراء؟\n\n"
            "لا يكفي الاعتماد على عنوان العقد أو الوصف المكتوب عليه لحسم طبيعته القانونية. "
            "التقييم العملي يبدأ بفحص أطراف التعاقد وصفة كل طرف، وموضوع العقد وصلته بالمرفق العام، "
            "والالتزامات التي يرتبها، وشروط التنفيذ والرقابة والجزاءات، والنصوص المنظمة للعلاقة.\n\n"
            "قبل التوقيع أو رفع نزاع، راجع هذه النقاط:\n"
            "1. صفة الجهة المتعاقدة وسند تمثيلها واختصاصها.\n"
            "2. الغرض الحقيقي من العقد وطبيعة الخدمة أو المشروع محل التعاقد.\n"
            "3. البنود التي تنظم سلطة الإدارة في المتابعة أو التعديل أو إنهاء العلاقة، إن وجدت.\n"
            "4. محاضر الطرح والترسية والمراسلات ومحاضر الاستلام والتنفيذ.\n"
            "5. شرط تسوية النزاع والجهة القضائية المختصة بعد مراجعة القواعد القانونية واجبة التطبيق.\n\n"
            "تنبيه: وجود جهة عامة طرفًا في العقد لا يغني وحده عن فحص باقي عناصر العلاقة، كما أن "
            "تحديد الاختصاص لا يصح قبل مراجعة العقد كاملًا والمستندات والوقائع. لا تعتمد على بند منفرد "
            "أو تسمية العقد دون دراسة السياق القانوني.\n\n"
            "الخلاصة: تمييز العقد الإداري مسألة تكييف قانوني تستلزم قراءة العقد وملف التعاقد والتنفيذ "
            "معًا؛ وأي رأي نهائي يتوقف على المستندات والنصوص واجبة التطبيق."
        )
    return ""


def _generate_if_needed(*, service, config, sheet_name, row_number, row, current, topic, bank_rows):
    """Generate the post and a mandatory fresh image derived from the complete post."""
    existing_post = str(row.get("المحتوى", "") or "").strip()
    existing_image_url = str(row.get("رابط الصورة", "") or "").strip()
    raw_id = row.get("ID", "") or f"row-{row_number}"
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in raw_id)
    image_path = GENERATED_DIR / f"{safe_id}.jpg"

    previous_context = build_previous_context(bank_rows) + "\n" + build_diversity_context(topic, build_previous_context(bank_rows))
    audience, audience_goal = infer_audience_persona(topic, existing_post, "LINKEDIN")
    visual_id, visual_name = choose_visual_concept(topic, existing_post)
    previous_context += f"\nAUDIENCE: {audience}\nAUDIENCE GOAL: {audience_goal}\nVISUAL CONCEPT: {visual_id} / {visual_name}"
    try:
        strategy_rows = get_values(service, config["sheet_id"], "StrategyRecommendations!A:I")
        if len(strategy_rows) > 1:
            latest_strategy = strategy_rows[-6:]
            previous_context += "\nCURRENT CONTENT STRATEGY SIGNALS:\n" + "\n".join(" | ".join(map(str, x)) for x in latest_strategy)
    except Exception as strategy_exc:
        print(f"Strategy context unavailable: {strategy_exc}")
    duplicate_score, duplicate_topic = _duplicate_score(topic, bank_rows)
    if duplicate_score >= 0.88:
        previous_context += f"\nIMPORTANT: avoid repeating this recent topic verbatim: {duplicate_topic}"

    # Research current law and verified judicial principles before generating any platform copy.
    sheet_legal_sources = str(row.get("المصادر القانونية", "") or "").strip()
    legal_sources = _research_and_persist_legal_sources(
        topic=topic,
        sheet_sources=sheet_legal_sources,
        service=service,
        config=config,
        sheet_name=sheet_name,
        row_number=row_number,
    )

    if _contains_foreign_jurisdiction_law(legal_sources):
        raise RuntimeError("FOREIGN_JURISDICTION_BLOCKED: Moroccan legal material cannot be used as Egyptian law.")

    if not has_verified_legal_source(legal_sources):
        # Research is an enrichment path, not a hard dependency for drafting.
        # A substantive original legal text already stored in the row can be used
        # as the sole factual basis; the citation validator still blocks every
        # precise statute/article/case reference absent from that supplied text.
        if _has_topic_matched_original_legal_text(topic, sheet_legal_sources):
            legal_sources = (
                "ORIGINAL LEGAL TEXT — supplied in the content queue; live web research unavailable. "
                "Use only the following text as the factual basis. Do not add statute numbers, "
                "article numbers, judgments, dates, penalties, deadlines, or exceptions not stated here.\n\n"
                + sheet_legal_sources
            )
            print("LEGAL RESEARCH DEGRADED MODE: using topic-matched original legal text; precise unsupported citations remain blocked.")
        else:
            raise RuntimeError(
                "LEGAL_SOURCE_GATE_BLOCKED: live research is unavailable and no substantive topic-matched original legal text exists."
            )

    # Never reuse a prior row's image brief for a new legal post: it can produce a visually unrelated image.
    image_brief = ""
    try:
        editorial_brief = build_editorial_brief(
            topic=topic,
            legal_sources=legal_sources,
            previous_context=previous_context,
        )
        print("EDITORIAL BRIEF READY: " + json.dumps(editorial_brief, ensure_ascii=False))
        result = generate_post(
            api_key=config["gemini_api_key"],
            model=config["gemini_model"],
            topic=topic,
            legal_sources=legal_sources,
            previous_context=previous_context,
            editorial_brief=editorial_brief,
        )
        post = str(result.get("post", "") or "").strip() or _fallback_post(topic, legal_sources)
        if _contains_foreign_jurisdiction_law(post):
            raise RuntimeError("FOREIGN_JURISDICTION_BLOCKED: generated article contains Moroccan legal rules.")
        if not _topic_post_aligned(topic, post):
            first_family = _legal_topic_family(post)
            expected_family = _legal_topic_family(topic)
            print(
                "TOPIC_ALIGNMENT_REPAIR: first draft rejected before publication; "
                f"expected={expected_family}; received={first_family}; retry=1"
            )
            repair_context = (
                previous_context
                + "\\n\\nMANDATORY LEGAL TOPIC CORRECTION — PRIOR DRAFT REJECTED:"
                + f"\\nScheduled topic (must control the entire post): {topic}"
                + f"\\nRequired legal family: {expected_family}"
                + f"\\nRejected draft family: {first_family}"
                + "\\nDiscard the prior draft completely. Write a new post ONLY about the scheduled topic and its required legal family. "
                + "Do not drift into criminal, family, employment, company, contract, rent, or payment law unless that is the scheduled topic. "
                + "Use only the supplied legal sources for legal propositions. If the topic cannot be supported, state the limitation rather than changing subjects."
            )
            repair_brief = build_editorial_brief(
                topic=topic,
                legal_sources=legal_sources,
                previous_context=repair_context,
            )
            repaired_result = generate_post(
                api_key=config["gemini_api_key"],
                model=config["gemini_model"],
                topic=topic,
                legal_sources=legal_sources,
                previous_context=repair_context,
                editorial_brief=repair_brief,
            )
            repaired_post = str(repaired_result.get("post", "") or "").strip()
            if _contains_foreign_jurisdiction_law(repaired_post):
                raise RuntimeError("FOREIGN_JURISDICTION_BLOCKED: repaired draft contains foreign legal rules.")
            if not repaired_post or not _topic_post_aligned(topic, repaired_post):
                recovery_post = _topic_aligned_recovery_post(topic, legal_sources)
                if recovery_post and _topic_post_aligned(topic, recovery_post):
                    repaired_post = recovery_post
                    repaired_result = {
                        "post": recovery_post,
                        "image_brief": "",
                        "review_level": "ADVISORY",
                        "review_flags": ["BOUNDED_TOPIC_ALIGNED_RECOVERY_DRAFT"],
                    }
                    print(
                        "TOPIC_ALIGNMENT_RECOVERY: model repair drifted; "
                        "using conservative topic-specific recovery draft after the same alignment gate."
                    )
                else:
                    message = (
                        "TOPIC_CONTENT_MISMATCH: generated post remained outside the scheduled legal topic after one bounded repair; "
                        f"topic_family={expected_family} first_post_family={first_family} "
                        f"repair_post_family={_legal_topic_family(repaired_post)}"
                    )
                    update_row(service, config["sheet_id"], sheet_name, row_number, {
                        "الحالة": "FAILED",
                        "آخر خطأ": message[:1500],
                        "وقت آخر تشغيل": current.isoformat(),
                    })
                    raise RuntimeError(message)
            result = repaired_result
            post = repaired_post
            print("TOPIC_ALIGNMENT_REPAIR: repaired or deterministic recovery draft passed the same legal-topic gate; continuing normal legal review and publication checks.")
        # Keep the scene brief produced alongside the post: this was the stable,
        # working path before the separate post-to-scene rewrite was introduced.
        image_brief = str(result.get("image_brief", "") or "").strip() or image_brief
        review_level = str(result.get("review_level", "CLEAR") or "CLEAR").upper()
        review_text = " | ".join(str(x).strip() for x in result.get("review_flags", []) if str(x).strip())
    except Exception as exc:
        if "TOPIC_CONTENT_MISMATCH" in str(exc):
            raise
        # If the queue already contains the original legal text, preserve it rather
        # than replacing it with generic filler when the writing model is unavailable.
        post = existing_post if existing_post and _has_topic_matched_original_legal_text(topic, sheet_legal_sources) else _fallback_post(topic, legal_sources)
        review_level = "ADVISORY"
        review_text = f"Content generation unavailable; fallback text used: {exc}"
        print(f"Content generation unavailable — continuing with fallback content: {exc}")

    # A fresh, post-aligned image is mandatory for social publication.
    # Prefer the image_brief produced with the post; derive a scene separately
    # only when a fallback post has no usable brief. If image generation/QA fails,
    # fail this row and let the scheduler retry instead of publishing text-only.
    generated_image_path = None
    image_url = ""
    image_path = GENERATED_DIR / f"{safe_id}.jpg"
    try:
        visual_description = _ensure_contemporary_visual_brief(
            topic=topic,
            post=post,
            brief=image_brief,
            api_key=config["gemini_api_key"],
            model=config["gemini_model"],
        )
        print(f"POST-ALIGNED IMAGE BRIEF: {visual_description}")
        image_qa_summary = ""
        image_qa_score = ""
        image_qa_status = "QA_REJECTED"
        prior_image_qa_attempts = _image_qa_attempt_count(row)
        stored_qa_policy = str(row.get("Image QA Policy Version", "") or "").strip()
        if stored_qa_policy != IMAGE_QA_POLICY_VERSION:
            # A changed visual brief/QA policy gets one fresh retry budget. This also
            # releases rows previously stuck at the old three-attempt rejection limit.
            print(
                "IMAGE QA POLICY MIGRATION: "
                f"{stored_qa_policy or 'legacy/blank'} -> {IMAGE_QA_POLICY_VERSION}; resetting stale retry count."
            )
            prior_image_qa_attempts = 0
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "Image QA Attempt": "0",
                "Image QA Policy Version": IMAGE_QA_POLICY_VERSION,
                "Image QA Issues": "",
            })
        if prior_image_qa_attempts >= MAX_IMAGE_QA_ATTEMPTS:
            raise ImageQAError(
                "IMAGE_QA_RETRY_BUDGET_EXHAUSTED: the scene brief requires correction before another automatic generation."
            )
        image_qa_attempt = prior_image_qa_attempts
        # Persistent duplicate registry lives in the shared Content sheet, not the ephemeral runner.
        registry_values = get_values(service, config["sheet_id"], f"{sheet_name}!A:BZ")
        registry_headers = [str(x or "").strip() for x in registry_values[0]] if registry_values else []
        known_image_hashes = set()
        for registry_raw in registry_values[1:]:
            registry_row = row_to_dict(registry_raw, registry_headers)
            if str(registry_row.get("ID", "")).strip() == str(row.get("ID", "")).strip():
                continue
            saved_hash = str(registry_row.get("Image SHA256", "")).strip().lower()
            if saved_hash:
                known_image_hashes.add(saved_hash)
        # Carry the previous run's QA findings into the next bounded retry.
        regeneration_notes = str(row.get("Image QA Issues", "") or "").strip()
        remaining_attempts = MAX_IMAGE_QA_ATTEMPTS - prior_image_qa_attempts
        attempt_limit = min(IMAGE_QA_ATTEMPTS_PER_RUN, remaining_attempts)
        for attempt_number in range(1, attempt_limit + 1):
            image_qa_attempt = prior_image_qa_attempts + attempt_number
            image_path.unlink(missing_ok=True)
            attempt_brief = (
                build_image_regeneration_brief(visual_description, regeneration_notes)
                if regeneration_notes else visual_description
            )
            try:
                try:
                    recovery_offset = max(0, int(str(row.get("Recovery Attempts Total", "0") or "0"))) * IMAGE_QA_ATTEMPTS_PER_RUN
                except (TypeError, ValueError):
                    recovery_offset = 0
                provider_attempt = image_qa_attempt + recovery_offset
                image_provider = _image_provider_for_attempt(provider_attempt)
                print(f"IMAGE PROVIDER ROTATION: local_attempt={image_qa_attempt} recovery_offset={recovery_offset} provider_attempt={provider_attempt} provider={image_provider}")
                create_legal_image(
                    topic=topic,
                    image_brief=attempt_brief,
                    post_context=post,
                    visual_description=attempt_brief,
                    output_path=str(image_path),
                    cloudflare_account_id=config["cloudflare_account_id"],
                    cloudflare_api_token=config["cloudflare_api_token"],
                    api_key=config.get("gemini_api_key", ""),
                    provider=image_provider,
                    known_image_hashes=known_image_hashes,
                )
                image_sha256 = assert_image_not_duplicate(str(image_path), reference_dir=str(GENERATED_DIR), known_hashes=known_image_hashes)
            except Exception as generation_exc:
                image_qa_summary = f"Image generation attempt {image_qa_attempt} failed: {generation_exc}"
                print(image_qa_summary)
                if attempt_number >= attempt_limit:
                    if "DUPLICATE_POST_IMAGE_BLOCKED" in str(generation_exc):
                        raise ImageQAError(image_qa_summary) from generation_exc
                    raise ImageGenerationError(image_qa_summary) from generation_exc
                regeneration_notes = (
                    "Create a substantially different photographic scene with different subject, camera position, "
                    "objects, and background. Do not reproduce any earlier post image."
                    if "DUPLICATE_POST_IMAGE_BLOCKED" in str(generation_exc)
                    else regeneration_notes
                )
                continue

            if not image_path.is_file() or image_path.stat().st_size == 0:
                image_qa_summary = f"Image generation attempt {image_qa_attempt} returned an empty file."
                print(image_qa_summary)
                if attempt_number >= attempt_limit:
                    raise ImageGenerationError(image_qa_summary)
                continue

            # Publication is fail-closed: an image that was not semantically
            # inspected must never be treated as approved.
            try:
                image_qa = qa_image(
                    api_key=config["gemini_api_key"],
                    image_path=str(image_path),
                    topic=topic,
                    image_brief=attempt_brief,
                )
            except Exception as qa_exc:
                image_qa_summary = f"IMAGE_QA_UNAVAILABLE_BLOCKED on attempt {image_qa_attempt}: {qa_exc}"
                image_path.unlink(missing_ok=True)
                raise ImageQAError(image_qa_summary) from qa_exc

            image_qa_summary = summarize_qa(image_qa)
            image_qa_score = str(image_qa.get("overall_score", ""))
            if bool(image_qa.get("women_or_girls_detected", False)):
                image_path.unlink(missing_ok=True)
                raise ImageQAError(
                    "Image contains a woman or girl; semantic QA rejected the image and blocked publication."
                )
            if str(image_qa.get("decision", "")).upper() == "PASS":
                image_qa_status = "PASS"
                break

            image_qa_status = "QA_REJECTED"
            regeneration_notes = str(image_qa.get("regeneration_prompt", "") or "").strip()
            if not regeneration_notes:
                regeneration_notes = "Remove every visible distortion, malformed anatomy, duplicate object, and unrelated element."
            print(
                f"IMAGE SEMANTIC QA: rejected attempt {image_qa_attempt}/3; "
                f"regenerating. Issues: {image_qa_summary}"
            )
            if attempt_number < attempt_limit:
                try:
                    revised_visual_description = generate_image_scene_from_post(
                        api_key=config.get("gemini_api_key", ""),
                        model=config.get("gemini_model", ""),
                        post=post,
                        topic=topic,
                        previous_scene=visual_description,
                        qa_feedback=regeneration_notes,
                    )
                    if revised_visual_description and revised_visual_description != visual_description:
                        visual_description = revised_visual_description
                        regeneration_notes = ""
                        print("IMAGE SCENE REBRIEF: replaced rejected scene with a new post-grounded visual concept.")
                except Exception as rebrief_exc:
                    print(f"IMAGE SCENE REBRIEF unavailable; preserving original brief and QA correction: {rebrief_exc}")

        if image_qa_status != "PASS":
            image_path.unlink(missing_ok=True)
            raise ImageQAError(
                f"IMAGE_QA_REJECTED_BLOCKED: no image passed semantic QA after {image_qa_attempt} attempt(s): {image_qa_summary}"
            )

        generated_image_path = image_path
        image_url = github_raw_url(str(image_path))
        print(f"IMAGE SEMANTIC QA: PASS on attempt {image_qa_attempt} | {image_qa_summary}")
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "رابط الصورة": image_url,
                "Image SHA256": image_sha256,
                "Image Mode": "POST_GENERATED_IMAGE_BRIEF",
                "Image QA Attempt": str(image_qa_attempt),
                "Image QA Policy Version": IMAGE_QA_POLICY_VERSION,
                "Image QA Status": image_qa_status,
                "Image QA Score": image_qa_score,
                "Image QA Issues": image_qa_summary[:1500],
                "المحتوى": post,
                "وصف الصورة": visual_description,
                "وقت آخر تشغيل": current.isoformat(),
                "آخر خطأ": "",
            })
        except Exception as state_exc:
            print(f"Image state update failed; generated image remains usable and publication continues: {state_exc}")
        print(f"IMAGE GENERATION COMPLETED: path={image_path}")
    except Exception as image_exc:
        # A semantic-QA failure is not a provider outage. Never bypass a failed
        # or unavailable QA gate with generic artwork.
        if isinstance(image_exc, ImageQAError):
            image_url = ""
            generated_image_path = None
            image_path.unlink(missing_ok=True)
            state_error = ""
            try:
                update_row(service, config["sheet_id"], sheet_name, row_number, {
                    "رابط الصورة": "",
                    "Image QA Attempt": str(locals().get("image_qa_attempt", 0)),
                    "Image QA Policy Version": IMAGE_QA_POLICY_VERSION,
                    "Image QA Status": "IMAGE_QA_BLOCKED",
                    "Image QA Issues": str(image_exc)[:1500],
                    "Image Mode": "IMAGE_REQUIRED_BLOCKED",
                    "المحتوى": post,
                    "الحالة": "FAILED",
                    "آخر خطأ": f"IMAGE_QA_BLOCKED: {image_exc}"[:1500],
                    "وقت آخر تشغيل": current.isoformat(),
                })
            except Exception as state_exc:
                state_error = f"; Sheet state update also failed: {state_exc}"
            raise ImageGenerationError(f"IMAGE_QA_BLOCKED: {image_exc}{state_error}") from image_exc

        # No generic fallback is permitted: image-provider exhaustion is a hard
        # publication blocker, not a reason to substitute unrelated legal artwork.
        image_url = ""
        generated_image_path = None
        image_path.unlink(missing_ok=True)
        state_error = ""
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "رابط الصورة": "",
                "Image QA Attempt": str(locals().get("image_qa_attempt", 0)),
                "Image QA Status": "IMAGE_UNAVAILABLE_BLOCKED",
                "Image QA Issues": str(image_exc)[:1500],
                "Image Mode": "IMAGE_REQUIRED_BLOCKED",
                "المحتوى": post,
                "الحالة": "FAILED",
                "آخر خطأ": f"IMAGE_REQUIRED_BLOCKED: {image_exc}"[:1500],
                "وقت آخر تشغيل": current.isoformat(),
            })
        except Exception as state_exc:
            state_error = f"; Sheet state update also failed: {state_exc}"
        raise ImageGenerationError(
            f"IMAGE_REQUIRED_BLOCKED: no topic-specific, QA-approved image is available: {image_exc}{state_error}"
        ) from image_exc

    return post, image_url, generated_image_path, review_level, review_text, legal_sources


def _backfill_latest_three_comment_queues(*, service, config, sheet_name: str, rows: list[dict[str, str]], current) -> None:
    """One-time-safe historical engagement: only the three most recent published posts.
    Never scans or queues comments for older historical posts; new posts continue through process_row normally.
    """
    published = []
    for row_number, row in enumerate(rows, start=2):
        if _is_blogger_only_trend_row(row):
            continue
        status = str(row.get("الحالة", "")).strip().upper()
        if status != "PUBLISHED":
            continue
        if not (str(row.get("Facebook Post ID", "")).strip() or str(row.get("LinkedIn Post ID", "")).strip()):
            continue
        published.append((row_number, row))
    latest = published[-COMMENT_BACKFILL_LIMIT:]
    if not latest:
        return
    first_rank = max(1, len(published) - len(latest) + 1)
    for publication_rank, (row_number, row) in enumerate(latest, start=first_rank):
        fb_queue = str(row.get("Facebook Comment Queue", "") or "").strip()
        li_queue = str(row.get("LinkedIn Comment Queue", "") or "").strip()
        if fb_queue or li_queue:
            continue
        topic = sanitize_topic(str(row.get("الموضوع", "") or ""))
        post = str(row.get("المحتوى", "") or "").strip()
        if not topic or not post:
            continue
        try:
            editorial = _prepare_editorial_assets(config=config, topic=topic, facebook_post=post, legal_sources=legal_sources)
            editorial = _keep_variable_comments_separate(editorial)
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "Facebook Comment Queue": json.dumps(editorial["facebook_comments"], ensure_ascii=False),
                "LinkedIn Comment Queue": json.dumps(editorial["linkedin_comments"], ensure_ascii=False),
                "Facebook Comments Published": row.get("Facebook Comments Published", "") or "0",
                "LinkedIn Comments Published": row.get("LinkedIn Comments Published", "") or "0",
                "وقت آخر تشغيل": current.isoformat(),
            })
            print(f"Comment backfill queued: row={row_number} topic={topic} count={len(editorial['linkedin_comments'])}")
        except Exception as exc:
            print(f"Comment backfill failed for row {row_number}: {exc}")



def _is_bad_published_image(row: dict[str, str]) -> bool:
    mode = str(row.get("Image Mode", "") or "").strip().upper()
    qa = str(row.get("Image QA Status", "") or "").strip().upper()
    repair_attempted = qa in {"REPAIRED_SINGLE_GENERATION", "IMAGE_REPAIR_COMPLETE"}
    if repair_attempted:
        return False
    source_id = str(row.get("ID", "") or "").strip()
    image_url = str(row.get("رابط الصورة", "") or "").strip()
    missing_image = not image_url
    stale_source = bool(source_id and image_url and source_id not in image_url)
    return (
        missing_image
        or "FALLBACK" in mode or "FALLBACK" in qa
        or "DUPLICATE" in mode or "DUPLICATE" in qa
        or "IMAGE_REPAIR_FAILED" in mode or "IMAGE_REPAIR_GENERATION_FAILED" in qa
        or mode in {"IMAGE_REQUIRED", "NONE"}
        or stale_source
    )


def _repair_published_bad_image(*, service, config, sheet_name: str, row_number: int, row: dict[str, str], current) -> None:
    """
    Repair a post that was already published with a fallback/card image.

    The repair is deliberately narrow:
    - keep the exact published post text;
    - generate exactly one replacement image from that post;
    - delete the old social posts only after the new image exists;
    - publish the same text once with the replacement image;
    - clear the fallback marker so this path cannot repeat.
    """
    topic = str(row.get("الموضوع", "") or "").strip()
    post = str(row.get("المحتوى", "") or "").strip()
    if not topic or not post:
        raise RuntimeError("Image repair requires an existing topic and published post.")

    raw_id = str(row.get("ID", "") or f"row-{row_number}")
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in raw_id)
    image_path = GENERATED_DIR / f"{safe_id}.jpg"
    print(f"IMAGE REPAIR: deriving a new visual scene strictly from the published post for row {row_number}.")
    update_row(service, config["sheet_id"], sheet_name, row_number, {
        "Image QA Attempt": "1",
        "Image QA Status": "IMAGE_REPAIR_IN_PROGRESS",
        "وقت آخر تشغيل": current.isoformat(),
    })
    try:
        visual_description = _ensure_contemporary_visual_brief(
            topic=topic,
            post=post,
            brief="",
            api_key=config["gemini_api_key"],
            model=config["gemini_model"],
        )
        print(f"POST-DERIVED IMAGE REPAIR SCENE: {visual_description}")
        repair_provider = "auto"
        create_legal_image(
            topic=topic,
            image_brief=visual_description,
            post_context=post,
            visual_description=visual_description,
            output_path=str(image_path),
            cloudflare_account_id=config["cloudflare_account_id"],
            cloudflare_api_token=config["cloudflare_api_token"],
            api_key=config.get("gemini_api_key", ""),
            provider=repair_provider,
        )
        if not image_path.is_file() or image_path.stat().st_size == 0:
            raise ImageGenerationError("Replacement image file was empty.")
        try:
            image_qa = qa_image(
                api_key=config["gemini_api_key"],
                image_path=str(image_path),
                topic=topic,
                image_brief=visual_description,
            )
            image_qa_summary = summarize_qa(image_qa)
            print(f"IMAGE REPAIR SEMANTIC QA: {image_qa_summary}")
            if str(image_qa.get("decision", "")).upper() != "PASS":
                raise ImageQAError(
                    "Replacement image failed visual relevance/text QA; refusing to republish. "
                    + image_qa_summary
                )
        except ImageGenerationError:
            raise
        except Exception as qa_exc:
            image_qa_summary = f"IMAGE_QA_UNAVAILABLE_BLOCKED during published-image repair: {qa_exc}"
            image_path.unlink(missing_ok=True)
            raise ImageQAError(image_qa_summary) from qa_exc
        brand_published_image(str(image_path))
    except ImageGenerationError as exc:
        update_row(service, config["sheet_id"], sheet_name, row_number, {
            "Image QA Attempt": "1",
            "Image QA Status": "IMAGE_REPAIR_GENERATION_FAILED",
            "Image QA Issues": str(exc)[:1500],
            "Image Mode": "IMAGE_REPAIR_FAILED",
            "الحالة": "PARTIAL_FAILED",
            "آخر خطأ": f"IMAGE_REPAIR_GENERATION_FAILED: {exc}"[:1500],
            "وقت آخر تشغيل": current.isoformat(),
        })
        raise

    image_url = github_raw_url(str(image_path))
    facebook_old = str(row.get("Facebook Post ID", "") or "").strip()
    linkedin_old = str(row.get("LinkedIn Post ID", "") or "").strip()

    # Do not create duplicates. Remove the known bad posts before publishing
    # the repaired versions, and only after the replacement image is ready.
    if facebook_old:
        delete_facebook_post(
            post_id=facebook_old,
            page_access_token=config["facebook_page_access_token"],
            graph_version=config["facebook_graph_version"],
        )
    if linkedin_old:
        delete_linkedin_post(
            token=config["linkedin_access_token"],
            post_urn=linkedin_old,
        )

    facebook_post = append_facebook_engagement_cta(append_hashtags(sanitize_social_copy(_remove_facebook_page_link(post)), topic), topic)

    # Keep LinkedIn platform-native during image repair too. Never republish the
    # consumer-facing Facebook caption verbatim as a LinkedIn post.
    try:
        repair_editorial = _prepare_editorial_assets(
            config=config,
            topic=topic,
            facebook_post=post,
            legal_sources=str(row.get("المصادر القانونية", "") or ""),
        )
        linkedin_body = str(repair_editorial.get("linkedin_post", "") or "").strip()
        if not linkedin_body or len(linkedin_body) < 900:
            raise RuntimeError("LinkedIn repair copy did not meet the professional depth requirement.")
    except Exception as linkedin_repair_exc:
        print(f"LinkedIn repair copy generation unavailable: {linkedin_repair_exc}")
        # Safe fallback preserves the legal topic but reframes it for company
        # decision-makers and adds operational analysis rather than Facebook CTA.
        linkedin_body = (
            f"تستحق مسألة {sanitize_social_copy(topic)} النظر إليها من زاوية إدارة المخاطر داخل الشركة، "
            "وليس باعتبارها قاعدة قانونية منفصلة عن طريقة اتخاذ القرار. الأثر العملي يتوقف على الوقائع، "
            "والاتفاقات المكتوبة، والمستندات التي تثبت ما تم تنفيذه، ومسؤولية كل طرف عن الالتزام."
            "\n\n"
            f"{sanitize_social_copy(post)}"
            "\n\n"
            "عمليًا، تحتاج الإدارة إلى تحديد المستندات ذات الصلة، ومراجعة الالتزامات والمواعيد، "
            "وتوضيح المسؤول عن الإجراء وآلية إثبات تنفيذه. كما ينبغي تقييم أثر كل بديل على التشغيل "
            "والتكلفة والعلاقة التعاقدية، بدلًا من اتخاذ قرار سريع اعتمادًا على ملخص عام للقاعدة."
            "\n\n"
            "تساعد المراجعة القانونية المبكرة على اكتشاف نقاط الغموض وتوثيق القرار قبل أن يتحول الخلاف "
            "إلى نزاع. وتظل النتيجة مرتبطة بالنصوص النافذة والوقائع والمستندات الفعلية لكل حالة."
        )
    linkedin_post = append_hashtags(sanitize_social_copy(linkedin_body), topic)
    fb = publish_photo(
        page_id=config["facebook_page_id"],
        page_access_token=config["facebook_page_access_token"],
        graph_version=config["facebook_graph_version"],
        image_path=image_path,
        caption=facebook_post,
    )
    token = config["linkedin_access_token"]
    author = (config.get("linkedin_author_urn", "") or "").strip() or resolve_member_urn(token)
    li = publish_to_linkedin(
        token=token,
        author_urn=author,
        image_path=image_path,
        commentary=linkedin_post,
        first_comment="",
    )

    update_row(service, config["sheet_id"], sheet_name, row_number, {
        "الحالة": "PUBLISHED",
        "رابط الصورة": image_url,
        "Image Mode": "POST_DERIVED_AI_GENERATION",
        "Image QA Attempt": "1",
        "Image QA Status": "REPAIRED_SINGLE_GENERATION",
        "Image QA Score": "",
        "Image QA Issues": "",
        "Facebook Status": "PUBLISHED",
        "Facebook Post ID": fb["post_id"],
        "Facebook Comment Status": "QUEUED",
        "Facebook Reaction Status": "QUEUED",
        "LinkedIn Status": "PUBLISHED",
        "LinkedIn Post ID": li["post_urn"],
        "LinkedIn Comment Status": "QUEUED",
        "LinkedIn Reaction Status": "QUEUED",
        "آخر خطأ": "",
        "وقت آخر تشغيل": current.isoformat(),
    })
    print(f"IMAGE REPAIR COMPLETE: row={row_number} | Facebook={fb['post_id']} | LinkedIn={li['post_urn']}")
    try:
        add_published_post(
            service,
            config["sheet_id"],
            source_row_id=row.get("ID", ""),
            topic=topic,
            content=facebook_post,
            publish_date=current.date().isoformat(),
            facebook_post_id=fb["post_id"],
            linkedin_post_id=li["post_urn"],
            image_url=image_url,
            legal_sources=legal_sources,
            angle=row.get("ملاحظات", ""),
            objective="IMAGE_REPAIR",
            review_level="CLEAR",
        )
    except Exception as exc:
        print(f"Image repair PostBank logging failed: {exc}")


def _process_row_once(*, service, config, sheet_name: str, row_number: int, row: dict[str, str], current) -> None:
    if _is_blogger_only_trend_row(row):
        raise RuntimeError(
            "BLOGGER_ONLY_TREND_BLOCKED_FROM_SOCIAL: Egypt trend rows are reserved for Blogger and cannot publish to Facebook or LinkedIn."
        )
    topic = row.get("الموضوع", "").strip()
    if not topic:
        raise RuntimeError(f"Row {row_number} has no topic.")
    print(f"Processing row {row_number}: {topic}")
    original_status = str(row.get("الحالة", "")).strip().upper()
    if not DRY_RUN and original_status in {"PUBLISHED", "PARTIAL_FAILED"} and _is_bad_published_image(row):
        try:
            _repair_published_bad_image(
                service=service,
                config=config,
                sheet_name=sheet_name,
                row_number=row_number,
                row=row,
                current=current,
            )
        except Exception as repair_exc:
            print(f"Image repair failed; existing publication remains untouched and the pipeline continues: {repair_exc}")
        return

    if DRY_RUN:
        bank_rows = get_bank_rows(service, config["sheet_id"])
        post, _, image_path, level, reason, legal_sources = _generate_if_needed(service=service, config=config, sheet_name=sheet_name, row_number=row_number, row=row, current=current, topic=topic, bank_rows=bank_rows)
        editorial = _prepare_editorial_assets(config=config, topic=topic, facebook_post=post, legal_sources=legal_sources)
        print(f"DRY RUN: Facebook comments={len(editorial['facebook_comments'])}/20 | LinkedIn comments={len(editorial['linkedin_comments'])}/5 | image={image_path}")
        return

    update_row(service, config["sheet_id"], sheet_name, row_number, {"الحالة": "PROCESSING" if original_status not in {"FAILED", "PARTIAL_FAILED", "READY_FOR_SOCIAL_PUBLISH"} else original_status, "آخر خطأ": "", "وقت آخر تشغيل": current.isoformat()})
    bank_rows = get_bank_rows(service, config["sheet_id"])
    pillar, objective = classify(topic, row.get("المحتوى", ""))
    try:
        post, image_url, image_path, review_level, review_text, legal_sources = _generate_if_needed(service=service, config=config, sheet_name=sheet_name, row_number=row_number, row=row, current=current, topic=topic, bank_rows=bank_rows)
        duplicate_reason = _duplicate_publication_reason(
            service=service, config=config, sheet_name=sheet_name, row_number=row_number,
            row=row, post=post, bank_rows=bank_rows,
        )
        if duplicate_reason:
            diagnostic = "DUPLICATE_PUBLICATION_BLOCKED: " + duplicate_reason
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "الحالة": "BLOCKED_DUPLICATE",
                "آخر خطأ": diagnostic[:1500],
                "Recovery Failure Class": "DUPLICATE_PUBLICATION",
                "Recovery Strategy": "MANUAL_REVIEW",
                "Recovery Next At": "HOLD",
                "وقت آخر تشغيل": current.isoformat(),
            })
            print(f"PUBLICATION SAFETY GATE: row={row_number} blocked before platform delivery: {diagnostic}")
            return
        # Persist the final generated post on every successful generation, including when
        # an existing image is reused. Downstream workers must never depend on image generation
        # to obtain the canonical post text.
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "المحتوى": post,
                "وصف الصورة": str(row.get("وصف الصورة", "") or "").strip(),
                "رابط الصورة": image_url,
            })
            row["المحتوى"] = post
            print(f"Canonical post content persisted for row {row_number}.")
        except Exception as content_state_exc:
            print(f"Canonical post content persistence unavailable for row {row_number}: {content_state_exc}")
        image_available = bool(image_path and Path(image_path).is_file() and Path(image_path).stat().st_size > 0)
        if not image_available:
            raise ImageGenerationError("IMAGE_REQUIRED_BLOCKED: no valid image file is available; text-only publishing is disabled.")
        if not post:
            post = _fallback_post(topic, row.get("المصادر القانونية", ""))
        try:
            editorial = _prepare_editorial_assets(config=config, topic=topic, facebook_post=post, legal_sources=legal_sources)
            editorial = _keep_variable_comments_separate(editorial)
        except Exception as editorial_exc:
            # Legal/editorial review is mandatory. Never fail open into publication
            # when the reviewer, its evidence gate, or the deterministic citation
            # validator fails.
            raise RuntimeError(
                f"MANDATORY_LEGAL_REVIEW_BLOCKED_PUBLICATION: {editorial_exc}"
            ) from editorial_exc
        editorial["facebook_comments"] = [sanitize_social_copy(x) for x in editorial.get("facebook_comments", []) if sanitize_social_copy(x)]
        editorial["linkedin_comments"] = [sanitize_social_copy(x) for x in editorial.get("linkedin_comments", []) if sanitize_social_copy(x)]
        facebook_post = append_facebook_engagement_cta(append_hashtags(sanitize_social_copy(_remove_facebook_page_link(editorial["facebook_post"])), topic), topic)
        linkedin_body, _ = split_hashtags(editorial.get("linkedin_post", ""))
        linkedin_post = append_hashtags(sanitize_social_copy(linkedin_body), topic)
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "Facebook Comment Queue": json.dumps(editorial["facebook_comments"], ensure_ascii=False),
                "LinkedIn Comment Queue": json.dumps(editorial["linkedin_comments"], ensure_ascii=False),
                "Facebook Comments Published": row.get("Facebook Comments Published", "") or "0",
                "LinkedIn Comments Published": row.get("LinkedIn Comments Published", "") or "0",
            })
        except Exception as queue_exc:
            print(f"Engagement queue persistence unavailable — social publication continues: {queue_exc}")


        facebook_post_id = str(row.get("Facebook Post ID", "") or "").strip() if original_status in {"FAILED", "PARTIAL_FAILED", "READY_FOR_SOCIAL_PUBLISH"} else ""
        linkedin_post_id = str(row.get("LinkedIn Post ID", "") or "").strip() if original_status in {"FAILED", "PARTIAL_FAILED", "READY_FOR_SOCIAL_PUBLISH"} else ""
        facebook_comments = 0
        linkedin_comments = 0
        linkedin_interaction_errors: list[str] = []
        publication_errors: list[str] = []

        if facebook_post_id and str(row.get("Facebook Status", "")).strip().upper() == "PUBLISHED":
            print(f"Idempotency: Facebook already published as {facebook_post_id}; skipping duplicate publish.")
        else:
            try:
                facebook = publish_photo(
                    page_id=config["facebook_page_id"],
                    page_access_token=config["facebook_page_access_token"],
                    graph_version=config["facebook_graph_version"],
                    image_path=image_path,
                    caption=facebook_post,
                )
                facebook_post_id = facebook["post_id"]
                row["Facebook Status"] = "PUBLISHED"
                try:
                    update_row(service, config["sheet_id"], sheet_name, row_number, {"Facebook Status": "PUBLISHED", "Facebook Post ID": facebook_post_id,
                "Facebook Post URL": f"https://www.facebook.com/{facebook_post_id}" if facebook_post_id else "", "Facebook Comment Status": "QUEUED", "Facebook Reaction Status": "QUEUED"})
                except Exception as state_exc:
                    print(f"Facebook state persistence unavailable after successful publish: {state_exc}")
                try:
                    print("Facebook engagement queued for dedicated worker.")
                except Exception as exc:
                    print(f"Facebook comment engine failed: {exc}")
            except FacebookPublishError as exc:
                error = f"Facebook: {exc}"
                publication_errors.append(error)
                row["Facebook Status"] = "FAILED"
                try:
                    update_row(service, config["sheet_id"], sheet_name, row_number, {"Facebook Status": "FAILED", "آخر خطأ": error})
                except Exception as state_exc:
                    print(f"Facebook failure state could not be persisted: {state_exc}")
                print(f"Facebook failure notification deferred until row recovery is exhausted: {exc}")

        linkedin_status = str(row.get("LinkedIn Status", "")).strip().upper()
        if linkedin_post_id and linkedin_status == "PUBLISHED":
            print(f"Idempotency: LinkedIn post already published as {linkedin_post_id}; skipping duplicate LinkedIn post.")
        else:
            try:
                token = config["linkedin_access_token"]
                author = (config.get("linkedin_author_urn", "") or "").strip() or resolve_member_urn(token)
                linkedin = publish_to_linkedin(
                    token=token,
                    author_urn=author,
                    image_path=image_path,
                    commentary=linkedin_post,
                    first_comment="",
                )
                linkedin_post_id = linkedin["post_urn"]
                row["LinkedIn Status"] = "PUBLISHED"
                comment_result = linkedin.get("comment") or {}
                like_result = linkedin.get("like") or {}
                linkedin_interaction_errors.extend([x for x in (comment_result.get("error"), like_result.get("error")) if x])
                try:
                    update_row(
                        service,
                        config["sheet_id"],
                    sheet_name,
                    row_number,
                    {
                        "LinkedIn Status": "PUBLISHED",
                        "LinkedIn Post ID": linkedin_post_id,
                        "LinkedIn Post URL": f"https://www.linkedin.com/feed/update/{linkedin_post_id}/" if linkedin_post_id else "",
                        "LinkedIn Comment Status": "QUEUED",
                        "LinkedIn Reaction Status": "QUEUED",
                        "آخر خطأ": " | ".join(linkedin_interaction_errors)[:1500],
                        },
                    )
                except Exception as state_exc:
                    print(f"LinkedIn state persistence unavailable after successful publish: {state_exc}")
            except LinkedInPublishError as exc:
                error = f"LinkedIn: {exc}"
                publication_errors.append(error)
                auth_rejected = "HTTP 401" in str(exc).upper() or "USERINFO FAILED" in str(exc).upper() or "TOKEN HAS EXPIRED" in str(exc).upper()
                row["LinkedIn Status"] = "BLOCKED_TOKEN" if auth_rejected else "FAILED"
                try:
                    update_row(service, config["sheet_id"], sheet_name, row_number, {"LinkedIn Status": row["LinkedIn Status"], "آخر خطأ": error})
                except Exception as state_exc:
                    print(f"LinkedIn failure state could not be persisted: {state_exc}")
                print(f"LinkedIn failure notification deferred until row recovery is exhausted: {exc}")

        fb_ok = bool(facebook_post_id) and str(row.get("Facebook Status", "") or "").strip().upper() == "PUBLISHED"
        li_post_ok = bool(linkedin_post_id) and str(row.get("LinkedIn Status", "") or "").strip().upper() == "PUBLISHED"
        if not fb_ok and not li_post_ok:
            final_status = "FAILED"
        elif fb_ok and li_post_ok:
            final_status = "PUBLISHED"
        else:
            final_status = "PARTIAL_FAILED"
        final_error = " | ".join(publication_errors + linkedin_interaction_errors)[:1500]
        update_row(
            service,
            config["sheet_id"],
            sheet_name,
            row_number,
            {
                "الحالة": final_status,
                "Facebook Status": "PUBLISHED" if fb_ok else "FAILED",
                "Facebook Post ID": facebook_post_id,
                "Facebook Post URL": f"https://www.facebook.com/{facebook_post_id}" if facebook_post_id else "",
                "LinkedIn Status": "PUBLISHED" if li_post_ok else ("BLOCKED_TOKEN" if str(row.get("LinkedIn Status", "")).strip().upper() == "BLOCKED_TOKEN" else "FAILED"),
                "LinkedIn Post ID": linkedin_post_id,
                        "LinkedIn Post URL": f"https://www.linkedin.com/feed/update/{linkedin_post_id}/" if linkedin_post_id else "",
                "LinkedIn Comment Status": "QUEUED" if li_post_ok else str(row.get("LinkedIn Comment Status", "")).strip().upper(),
                "LinkedIn Reaction Status": "QUEUED" if li_post_ok else str(row.get("LinkedIn Reaction Status", "")).strip().upper(),
                "وقت آخر تشغيل": current.isoformat(),
                "آخر خطأ": final_error,
            },
        )
        if final_status == "PUBLISHED":
            try:
                add_published_post(service, config["sheet_id"], source_row_id=row.get("ID", ""), topic=topic, content=facebook_post, publish_date=current.date().isoformat(), facebook_post_id=facebook_post_id, linkedin_post_id=linkedin_post_id, image_url=image_url or "", legal_sources=row.get("المصادر القانونية", ""), angle=row.get("ملاحظات", ""), objective=objective, review_level=review_level)
                log_publication(service, config["sheet_id"], source_row_id=row.get("ID", ""), topic=topic, pillar=pillar, objective=objective, facebook_post_id=facebook_post_id, linkedin_post_id=linkedin_post_id, facebook_comments="0", linkedin_comments="0", status=final_status)
                record_fingerprint(service, config["sheet_id"], post_id=facebook_post_id, topic=topic, post=facebook_post, angle=row.get("ملاحظات", ""), objective=objective, platform="FACEBOOK")
                record_fingerprint(service, config["sheet_id"], post_id=linkedin_post_id, topic=topic, post=linkedin_post, angle=row.get("ملاحظات", ""), objective=objective, platform="LINKEDIN")
            except Exception as exc:
                print(f"PostBank/Analytics logging failed: {exc}")
            notify(
                f"✅ Khyrat Legal Content Engine — تم التحقق من النشر\nالموضوع: {topic}\n"
                f"Facebook: https://www.facebook.com/{facebook_post_id}\n"
                f"LinkedIn: https://www.linkedin.com/feed/update/{linkedin_post_id}/\n"
                "تم تسجيل رابط كل منشور بعد استلام معرّف النشر من المنصة.\n"
                "التعليقات: Facebook وLinkedIn في Queue للمعالجة بواسطة Engagement Worker."
            )
        else:
            detail = final_error or "Social publication did not complete."
            if str(row.get("LinkedIn Status", "")).strip().upper() == "BLOCKED_TOKEN" and fb_ok:
                print(f"LinkedIn token rejection will be reported once after recovery policy evaluation: {detail}")
                print(f"LinkedIn token rejected; Facebook succeeded. Automatic retries paused to prevent duplicate publishing: {detail}")
            else:
                print(f"Publication failure notification deferred until recovery is exhausted: {detail}")
                print(f"Non-blocking publication failure; scheduler will retry: {detail}")
        return
    except Exception as exc:
        print(f"Non-blocking pipeline error: {exc}")
        print(traceback.format_exc())
        previous_error = str(row.get("آخر خطأ", "") or "").strip()
        same_failure = (
            str(row.get("الحالة", "") or "").strip().upper() == "FAILED"
            and previous_error == str(exc)[:1500]
        )
        if not same_failure:
            try:
                update_row(service, config["sheet_id"], sheet_name, row_number, {
                    "الحالة": "FAILED",
                    "آخر خطأ": str(exc)[:1500],
                    "وقت آخر تشغيل": current.isoformat(),
                })
            except Exception as sheet_exc:
                print(f"Sheet failure recording error (also non-blocking): {sheet_exc}")
            print(f"Pipeline failure notification deferred until automatic recovery is exhausted: {exc}")
        else:
            print(f"Duplicate pipeline alert suppressed; unchanged failure remains retryable: {exc}")
        return



def _recovery_alert_required(attempt_count: int, error: str, last_alert: str) -> bool:
    """Return true once per persistent failure signature after three scheduler cycles."""
    return int(attempt_count) >= 3 and bool(str(error or "").strip()) and str(last_alert or "").strip() != str(error or "").strip()


def process_row(*, service, config, sheet_name: str, row_number: int, row: dict[str, str], current) -> None:
    """Run one isolated attempt, apply a failure-specific strategy and append an audit event."""
    started = time.monotonic()
    config = dict(config)
    prior_error = str(row.get("آخر خطأ", "") or "").strip()
    failure_class, strategy, next_action = classify_failure(prior_error, row)
    try:
        attempt_total = max(0, int(str(row.get("Recovery Attempts Total", "0") or "0"))) + 1
    except (TypeError, ValueError):
        attempt_total = 1
    working_row = dict(row)
    if str(row.get("الحالة", "")).strip().upper() in {"FAILED", "PARTIAL_FAILED"}:
        if failure_class == "VISUAL_ASSET":
            working_row["وصف الصورة"] = ""
            working_row["Image QA Attempt"] = "0"
            print(f"RECOVERY STRATEGY: row={row_number}; rebuild visual brief and restart provider rotation.")
        elif failure_class == "LEGAL_EVIDENCE":
            working_row["المصادر القانونية"] = ""
            print(f"RECOVERY STRATEGY: row={row_number}; force fresh primary-source research.")
        elif failure_class == "TRANSIENT_PROVIDER":
            fallback_model = str(config.get("gemini_fallback_model", "") or "").strip()
            if fallback_model:
                config["gemini_model"] = fallback_model
                print(f"RECOVERY STRATEGY: row={row_number}; switch to configured fallback model.")

    log_event(service, config["sheet_id"], timestamp=current.isoformat(), row_number=row_number,
              row=working_row, event="ATTEMPT_STARTED", failure_class=failure_class,
              strategy=strategy, attempt=attempt_total, outcome="RUNNING",
              reason=prior_error, next_action=next_action)
    pipeline_error = ""
    try:
        _process_row_once(service=service, config=config, sheet_name=sheet_name,
                          row_number=row_number, row=working_row, current=current)
    except Exception as pipeline_exc:
        diagnostic = f"UNHANDLED_PIPELINE_EXCEPTION: {type(pipeline_exc).__name__}: {pipeline_exc}"
        pipeline_error = diagnostic
        print(f"PIPELINE AUTO-RECOVERY: row={row_number}; {diagnostic}")
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "الحالة": "FAILED", "آخر خطأ": diagnostic[:1500],
                "وقت آخر تشغيل": current.isoformat(),
            })
        except Exception as persist_exc:
            print(f"PIPELINE AUTO-RECOVERY: could not persist failure state: {persist_exc}")
    try:
        values = get_values(service, config["sheet_id"], config["sheet_range"])
        latest = row_to_dict(values[row_number - 1]) if len(values) >= row_number else {}
    except Exception as state_read_exc:
        diagnostic = f"تعذر تحديث حالة الصف بعد محاولة التنفيذ: {type(state_read_exc).__name__}: {state_read_exc}"
        notify(f"🟠 تعذر قراءة حالة الصف بعد محاولة الاسترداد.\nالصف: {row_number}\nالتشخيص: {diagnostic[:900]}")
        log_event(service, config["sheet_id"], timestamp=now_cairo().isoformat(), row_number=row_number,
                  row=working_row, event="ATTEMPT_RESULT_UNKNOWN", failure_class=failure_class,
                  strategy=strategy, attempt=attempt_total, outcome="STATE_READ_FAILED",
                  reason=diagnostic, duration=time.monotonic()-started,
                  next_action="Inspect Google Sheets state; no blind republish.")
        return

    status = str(latest.get("الحالة", "") or "").strip().upper()
    error = str(latest.get("آخر خطأ", "") or "").strip()
    if not error and pipeline_error:
        error = pipeline_error
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {"آخر خطأ": error[:1500]})
        except Exception as error_state_exc:
            print(f"Recovery diagnostic persistence deferred (non-blocking): {error_state_exc}")
    duration = time.monotonic() - started
    if status not in {"FAILED", "PARTIAL_FAILED"}:
        log_event(service, config["sheet_id"], timestamp=now_cairo().isoformat(), row_number=row_number,
                  row=latest, event="ATTEMPT_FINISHED", failure_class=failure_class,
                  strategy=strategy, attempt=attempt_total, outcome="RECOVERED",
                  duration=duration, next_action="Row returned to normal publishing lifecycle.")
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {
                "Recovery Failure Class": "", "Recovery Strategy": "", "Recovery Next At": "",
                "Recovery Attempts Total": str(attempt_total),
            })
        except Exception as state_exc:
            print(f"Recovery success metadata persistence deferred: {state_exc}")
        return

    failure_class, strategy, next_action = classify_failure(error, latest)
    retry_at = next_retry_at(current, failure_class, attempt_total)
    try:
        update_row(service, config["sheet_id"], sheet_name, row_number, {
            "Recovery Failure Class": failure_class, "Recovery Strategy": strategy,
            "Recovery Next At": retry_at.isoformat() if retry_at else "HOLD",
            "Recovery Attempts Total": str(attempt_total),
        })
    except Exception as recovery_state_exc:
        print(f"Recovery policy metadata persistence deferred: {recovery_state_exc}")
    log_event(service, config["sheet_id"], timestamp=now_cairo().isoformat(), row_number=row_number,
              row=latest, event="ATTEMPT_FINISHED", failure_class=failure_class,
              strategy=strategy, attempt=attempt_total, outcome="FAILED",
              reason=error, duration=duration, next_action=next_action)
    if failure_class == "AUTHORIZATION":
        notify(f"🟠 الاسترداد الآلي متوقف لحين تجديد الصلاحية.\\nالصف: {row_number}\\nالموضوع: {latest.get('الموضوع', '')}\\nالسبب: {error[:900]}")
    if not error:
        error = "UNCLASSIFIED_FAILURE: الصف فشل دون تسجيل سبب؛ تمت جدولة إعادة المحاولة تلقائيًا."
    previous_error = str(row.get("آخر خطأ", "") or "").strip()
    try:
        previous_count = max(0, int(str(row.get("محاولات الاسترداد", "0") or "0")))
    except (TypeError, ValueError):
        previous_count = 0
    count = previous_count + 1 if previous_error == error else 1
    last_alert = str(latest.get("آخر تنبيه استرداد", "") or "").strip()
    try:
        update_row(service, config["sheet_id"], sheet_name, row_number, {
            "الحالة": "FAILED", "آخر خطأ": error[:1500],
            "محاولات الاسترداد": str(count), "وقت آخر تشغيل": current.isoformat(),
        })
    except Exception as persist_exc:
        print(f"PIPELINE AUTO-RECOVERY: failed to persist retry counter: {persist_exc}")
    print(f"PIPELINE AUTO-RECOVERY: row={row_number}; class={failure_class}; strategy={strategy}; attempt={attempt_total}; next={retry_at.isoformat() if retry_at else 'manual'}")
    if _recovery_alert_required(count, error, last_alert):
        notify(f"🚨 الصف ما زال قيد الاسترداد الآلي.\nالصف: {row_number}\nالموضوع: {latest.get('الموضوع', row.get('الموضوع', ''))}\nدورات الاسترداد: {count}\nالتشخيص: {error[:1000]}\nالاستراتيجية التالية: {strategy}")
        try:
            update_row(service, config["sheet_id"], sheet_name, row_number, {"آخر تنبيه استرداد": error[:1500]})
        except Exception as alert_state_exc:
            print(f"Recovery alert state persistence deferred: {alert_state_exc}")


def main() -> None:
    print("=" * 70)
    print("KHYRAT LEGAL CONTENT ENGINE - V2 SMART SOCIAL PIPELINE")
    print("=" * 70)
    current = now_cairo()
    print(f"Current Cairo time: {current.isoformat()}")
    config = load_config()
    service = create_service(config["service_account_info"])
    sheet_name = sheet_name_from_range(config["sheet_range"])
    ensure_headers(service, config["sheet_id"], sheet_name)
    values = get_values(service, config["sheet_id"], config["sheet_range"])
    if not values:
        print("No rows found.")
        return
    rows = [row_to_dict(row) for row in values[1:]]
    # Historical backfill is deliberately hard-limited to the latest 3 published posts.
    # This runs before normal scheduling; it never processes older posts.
    try:
        _backfill_latest_three_comment_queues(service=service, config=config, sheet_name=sheet_name, rows=rows, current=current)
    except Exception as exc:
        print(f"Latest-3 comment backfill unavailable; normal publishing continues: {exc}")
    repair_candidates = [
        (i, r) for i, r in enumerate(rows, start=2)
        if not _is_blogger_only_trend_row(r)
        and str(r.get("Recovery Next At", "") or "").strip().upper() != "HOLD"
        and str(r.get("الحالة", "")).strip().upper() == "PUBLISHED"
        and _is_bad_published_image(r)
    ]
    if repair_candidates:
        row_number, row = repair_candidates[0]
        print(f"Found published row requiring image repair: row={row_number}")
        try:
            process_row(service=service, config=config, sheet_name=sheet_name, row_number=row_number, row=row, current=current)
            refresh_dashboard(service, config["sheet_id"], config["sheet_range"])
        except Exception as exc:
            print(f"Image repair failed; normal publishing selection continues: {exc}")
            print(traceback.format_exc())

    # Reclaim orphaned PROCESSING rows; crashed runners must never strand queue items.
    for index, candidate_row in enumerate(rows, start=2):
        if str(candidate_row.get("Recovery Next At", "") or "").strip().upper() != "HOLD" and is_stale_processing(candidate_row, current, stale_minutes=35):
            stale_error = "STALE_PROCESSING_RECOVERED: prior runner exceeded the 35-minute lease."
            print(f"QUEUE INTELLIGENCE: reclaiming stale PROCESSING row={index}.")
            try:
                update_row(service, config["sheet_id"], sheet_name, index, {
                    "الحالة": "FAILED", "آخر خطأ": stale_error,
                    "Recovery Failure Class": "STALE_RUNNER",
                    "Recovery Strategy": "CLEAN_RESTART_BOUNDED",
                    "Recovery Next At": current.isoformat(),
                    "وقت آخر تشغيل": current.isoformat(),
                })
                candidate_row["الحالة"] = "FAILED"
                candidate_row["آخر خطأ"] = stale_error
                candidate_row["Recovery Next At"] = current.isoformat()
            except Exception as reclaim_exc:
                print(f"QUEUE INTELLIGENCE: stale row reclaim failed for row={index}: {reclaim_exc}")

    due_candidates = [(i, r) for i, r in enumerate(rows, start=2) if str(r.get("Recovery Next At", "") or "").strip().upper() != "HOLD" and _is_due(r, current)]
    failed_candidates = [(i, r) for i, r in enumerate(rows, start=2)
                         if str(r.get("Recovery Next At", "") or "").strip().upper() != "HOLD" and _failed_retry(r, current) and retry_is_due(r, current)]
    selected = choose_priority_candidate(due_candidates, failed_candidates)
    refresh_dashboard(service, config["sheet_id"], config["sheet_range"])
    if not selected:
        print("No due rows or cooldown-eligible failed rows found.")
        return
    row_number, row = selected
    try:
        process_row(service=service, config=config, sheet_name=sheet_name, row_number=row_number, row=row, current=current)
        refresh_dashboard(service, config["sheet_id"], config["sheet_range"])
    except Exception as exc:
        print(f"Top-level non-blocking row failure: {exc}")
        print(traceback.format_exc())


if __name__ == "__main__":
    main()
