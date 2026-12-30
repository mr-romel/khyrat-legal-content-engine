from __future__ import annotations

import os
import re
import json
import html
import hashlib
import tempfile
from urllib.parse import quote
from pathlib import Path
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps
import arabic_reshaper
from bidi.algorithm import get_display

from brand_identity import (
    BRAND_ACCENT, BRAND_OVERLAY_TEXT, BRAND_OVERLAY_SUBTEXT,
    BRAND_PRIMARY, BRAND_WHITE, FACEBOOK_BADGE_BLUE, BLOGGER_BADGE_GREEN,
    build_editorial_image_prompt,
)


# FLUX follows detailed editorial prompts more reliably than SDXL Lightning.
CLOUDFLARE_IMAGE_MODEL = "@cf/black-forest-labs/flux-2-dev"
CLOUDFLARE_IMAGE_MODEL_KLEIN = "@cf/black-forest-labs/flux-2-klein-9b"

CLOUDFLARE_IMAGE_ENDPOINT = (
    "https://api.cloudflare.com/client/v4/accounts/"
    "{account_id}/ai/run/"
    "@cf/black-forest-labs/flux-2-dev"
)


class ImageGenerationError(RuntimeError):
    """Raised when an image provider cannot generate a suitable image."""


def _image_provider_state_path() -> Path:
    return Path(os.getenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", "generated/image_provider_circuit_breaker.json"))


def _cairo_today() -> str:
    return datetime.now(ZoneInfo("Africa/Cairo")).date().isoformat()


def _read_image_provider_state() -> dict:
    path = _image_provider_state_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def is_image_provider_blocked(provider: str) -> bool:
    """Return true while a provider's daily quota circuit is open."""
    key = str(provider or "").strip().lower()
    if key == "cloudflare_klein":
        key = "cloudflare"
    state = _read_image_provider_state()
    entry = (state.get("providers") or {}).get(key, {})
    blocked_through = str(entry.get("blocked_through", "") or "")
    return bool(blocked_through and _cairo_today() <= blocked_through)


def block_image_provider_for_day(provider: str, reason: str) -> None:
    """Persist a provider circuit breaker through the end of the current Cairo day."""
    key = str(provider or "").strip().lower()
    if key == "cloudflare_klein":
        key = "cloudflare"
    path = _image_provider_state_path()
    state = _read_image_provider_state()
    providers = state.setdefault("providers", {})
    providers[key] = {
        "blocked_through": _cairo_today(),
        "blocked_at": datetime.now(ZoneInfo("Africa/Cairo")).isoformat(timespec="seconds"),
        "reason": str(reason or "Daily quota exhausted")[:1200],
    }
    state["version"] = 1
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    print(f"IMAGE_PROVIDER_CIRCUIT_OPEN: {key} is disabled until after {_cairo_today()} Cairo time.")


def assert_image_not_duplicate(image_path: str, reference_dir: str = "generated", threshold: float = 0.965, known_hashes: set[str] | None = None) -> str:
    """Reject exact/near-duplicate post images against previously generated root assets.

    Uses a normalized grayscale perceptual signature, not filenames or URLs.
    The current file is excluded. A repeated image is a hard publication blocker.
    """
    target = Path(image_path)
    if not target.is_file() or target.stat().st_size < 10_000:
        raise ImageGenerationError("Cannot run duplicate-image check on a missing or undersized image.")
    exact_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    if exact_hash in {str(value).strip().lower() for value in (known_hashes or set()) if str(value).strip()}:
        raise ImageGenerationError("DUPLICATE_POST_IMAGE_BLOCKED: exact image fingerprint already belongs to a previously published post.")
    try:
        with Image.open(target) as im:
            sample = ImageOps.fit(im.convert("L"), (32, 32)).resize((16, 16))
            pixels = list(sample.getdata())
            mean = sum(pixels) / len(pixels)
            signature = tuple(value >= mean for value in pixels)
    except Exception as exc:
        raise ImageGenerationError(f"Could not fingerprint generated image: {exc}") from exc

    directory = Path(reference_dir)
    if not directory.exists():
        return exact_hash
    for candidate in directory.glob("*"):
        if not candidate.is_file() or candidate.resolve() == target.resolve():
            continue
        if candidate.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            continue
        try:
            with Image.open(candidate) as im:
                sample = ImageOps.fit(im.convert("L"), (32, 32)).resize((16, 16))
                pixels = list(sample.getdata())
                mean = sum(pixels) / len(pixels)
                other = tuple(value >= mean for value in pixels)
            similarity = sum(a == b for a, b in zip(signature, other)) / len(signature)
            if similarity >= threshold:
                raise ImageGenerationError(
                    f"DUPLICATE_POST_IMAGE_BLOCKED: generated image is {similarity:.1%} perceptually similar to {candidate.name}."
                )
        except ImageGenerationError:
            raise
        except Exception as exc:
            print(f"Duplicate-image reference skipped ({candidate.name}): {exc}")
    return exact_hash

def _published_image_fingerprint(image_bytes: bytes, width: int, height: int) -> str:
    """Fingerprint a candidate after the exact crop, JPEG encoding and branding used for publication."""
    with tempfile.TemporaryDirectory(prefix="khyrat-image-fingerprint-") as temp_dir:
        candidate_path = Path(temp_dir) / "candidate.jpg"
        with Image.open(BytesIO(image_bytes)) as generated:
            portrait = ImageOps.fit(
                generated.convert("RGB"),
                (width, height),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.45),
            )
            portrait.save(candidate_path, format="JPEG", quality=94, optimize=True)
        brand_published_image(str(candidate_path))
        return hashlib.sha256(candidate_path.read_bytes()).hexdigest()


def _select_nonduplicate_image_candidate(
    candidates,
    known_image_hashes: set[str] | None = None,
    width: int = 576,
    height: int = 1024,
):
    """Choose the best scene-matched stock candidate after checking its final published fingerprint."""
    known = {str(value).strip().lower() for value in (known_image_hashes or set()) if str(value).strip()}
    available = []
    for score, asset_path, metadata in candidates:
        try:
            image_bytes = Path(asset_path).read_bytes()
            digest = _published_image_fingerprint(image_bytes, width, height) if known else ""
        except Exception as exc:
            print(f"Stock image candidate skipped because it could not be fingerprinted: {exc}")
            continue
        if digest and digest in known:
            print(f"Stock image candidate skipped because its final published fingerprint is already used: {Path(asset_path).name}")
            continue
        available.append((score, asset_path, metadata))
    if not available:
        raise ImageGenerationError(
            "NO_UNIQUE_SCENE_IMAGE: all scene-matched stock candidates duplicate previously published images."
        )
    available.sort(key=lambda item: item[0], reverse=True)
    return available[0]


def build_image_regeneration_brief(original_brief: str, correction_notes: str) -> str:
    """Apply QA corrections without contradicting the original scene requirements."""
    original = " ".join(str(original_brief or "").split()).strip()
    notes = " ".join(str(correction_notes or "").split()).strip()
    if not original:
        raise ValueError("The original visual brief is required for image regeneration.")
    if not notes:
        return original
    return (
        original
        + chr(10) + chr(10) + "QA CORRECTION — FIX ONLY THE IDENTIFIED DEFECT: "
        + notes[:900]
        + chr(10) + "PRESERVE THE ORIGINAL VISUAL BRIEF: Keep every required subject, person, action, "
        "setting, interaction, and legal prop stated above. Do not remove requested people or "
        "hands, do not replace the scene with a still life, and do not add new exclusions. "
        "Change only what is necessary to correct the QA findings."
    )



def _extract_image_bytes(
    response: requests.Response,
) -> bytes:
    """
    Cloudflare image model responses are binary image data.
    Handle the normal binary response and fail clearly otherwise.
    """

    content_type = (
        response.headers.get("content-type", "")
        .lower()
    )

    if content_type.startswith("image/"):
        return response.content

    # Defensive fallback in case the API returns JSON with image data.
    try:
        payload: dict[str, Any] = response.json()
    except ValueError as exc:
        raise ImageGenerationError(
            "Cloudflare returned a non-image response "
            f"with content-type: {content_type}"
        ) from exc

    if not payload.get("success", False):
        errors = payload.get("errors", [])
        raise ImageGenerationError(
            f"Cloudflare AI request failed: {errors or payload}"
        )

    result = payload.get("result")

    if isinstance(result, str):
        import base64

        try:
            return base64.b64decode(
                result,
                validate=True,
            )
        except Exception as exc:
            raise ImageGenerationError(
                "Cloudflare returned an invalid base64 image."
            ) from exc

    if isinstance(result, dict):
        image_b64 = result.get("image")

        if image_b64:
            import base64

            try:
                return base64.b64decode(
                    image_b64,
                    validate=True,
                )
            except Exception as exc:
                raise ImageGenerationError(
                    "Cloudflare returned invalid image data."
                ) from exc

    raise ImageGenerationError(
        "Cloudflare response did not contain image data."
    )


def _draw_arabic_text(draw, xy, text: str, *, font, fill, anchor=None):
    """Draw Arabic in logical order using Pillow's RTL layout engine when available."""
    options = {"font": font, "fill": fill, "direction": "rtl", "language": "ar"}
    if anchor:
        options["anchor"] = anchor
    try:
        draw.text(xy, str(text or ""), **options)
    except (TypeError, ValueError):
        # Older Pillow builds lack RAQM; reshape/reorder exactly once as fallback.
        fallback = {"font": font, "fill": fill}
        if anchor:
            fallback["anchor"] = anchor
        draw.text(xy, get_display(arabic_reshaper.reshape(str(text or ""))), **fallback)


def brand_published_image(image_path: str) -> str:
    """Apply the unified Ask Mahmoud professional identity to every published image."""
    path = Path(image_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ImageGenerationError("Cannot brand a missing image.")

    try:
        image = Image.open(path).convert("RGB")
        width, height = image.size
        draw = ImageDraw.Draw(image, "RGBA")
        strip_h = max(108, int(height * 0.13))
        y0 = height - strip_h
        navy = (*BRAND_PRIMARY, 232)
        gold = (*BRAND_ACCENT, 255)
        white = (*BRAND_WHITE, 255)
        draw.rectangle((0, y0, width, height), fill=navy)
        draw.rectangle((0, y0, width, y0 + max(4, int(height * 0.006))), fill=gold)

        font_candidates = [
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        font_path = next((p for p in font_candidates if Path(p).exists()), None)
        main_size = max(22, int(width * 0.032))
        sub_size = max(13, int(width * 0.016))
        main_font = ImageFont.truetype(font_path, main_size) if font_path else ImageFont.load_default()
        sub_font = ImageFont.truetype(font_path, sub_size) if font_path else ImageFont.load_default()
        right = width - max(22, int(width * 0.035))
        # The only permitted wording on the image is this exact approved line.
        # No platform names, extra descriptors, captions, or generated text.
        _draw_arabic_text(draw, (right, y0 + int(strip_h * 0.52)), BRAND_OVERLAY_TEXT,
                          font=main_font, fill=white, anchor="rm")

        # Platform symbols only: no "Facebook" or "Blogger" text labels.
        badge_d = max(30, min(int(strip_h * 0.48), int(width * 0.078)))
        badge_gap = max(10, int(badge_d * 0.24))
        badge_y = y0 + (strip_h - badge_d) // 2
        badge_x = max(18, int(width * 0.04))

        # Facebook: blue roundel with the recognizable white lowercase f.
        fx = badge_x
        draw.ellipse((fx, badge_y, fx + badge_d, badge_y + badge_d),
                     fill=(*FACEBOOK_BADGE_BLUE, 255))
        f_size = max(20, int(badge_d * 0.86))
        f_font = ImageFont.truetype(font_path, f_size) if font_path else ImageFont.load_default()
        fb = draw.textbbox((0, 0), "f", font=f_font)
        fw, fh = fb[2] - fb[0], fb[3] - fb[1]
        draw.text((fx + (badge_d-fw)/2-fb[0], badge_y + (badge_d-fh)/2-fb[1] - int(badge_d*0.06)),
                  "f", font=f_font, fill=white)

        # Blogger: green roundel with a white Blogger-style geometric B mark.
        bx = badge_x + badge_d + badge_gap
        draw.ellipse((bx, badge_y, bx + badge_d, badge_y + badge_d),
                     fill=(*BLOGGER_BADGE_GREEN, 255))
        mark_w = int(badge_d * 0.52)
        mark_h = int(badge_d * 0.62)
        mx = bx + (badge_d - mark_w) // 2
        my = badge_y + (badge_d - mark_h) // 2
        draw.rounded_rectangle((mx, my, mx + mark_w, my + mark_h),
                               radius=max(3, badge_d // 10), outline=white,
                               width=max(2, badge_d // 10))
        draw.line((mx + mark_w//2, my + 2, mx + mark_w//2, my + mark_h - 2),
                  fill=white, width=max(2, badge_d // 10))

        image.save(path, quality=94, optimize=True)
        return str(path)
    except Exception as exc:
        raise ImageGenerationError(
            f"Failed to apply mandatory image branding: {exc}"
        ) from exc



def _image_provider_timeout_seconds() -> int:
    """Keep image-provider outages bounded so five-scene reels cannot stall for 20 minutes."""
    try:
        return max(30, min(int(os.getenv("REEL_IMAGE_PROVIDER_TIMEOUT_SECONDS", "120")), 300))
    except (TypeError, ValueError):
        return 60


def _pixabay_tags_violate_cast_policy(tags: str) -> bool:
    """Reject stock metadata that signals women or female-coded statues before download."""
    tokens = set(re.findall(r"[a-z]+", str(tags or "").casefold()))
    disallowed = {
        "woman", "women", "girl", "girls", "female", "females",
        "lady", "ladies", "goddess", "statue", "statues",
        "sculpture", "sculptures", "figurine", "figurines",
        "mannequin", "mannequins",
    }
    return bool(tokens & disallowed)


def _pixabay_scene_queries(topic: str, visual_description: str) -> tuple[str, str]:
    """Build concise, subject-led stock-search queries rather than camera-direction queries."""
    stopwords = {
        "a", "an", "the", "of", "with", "and", "or", "beside", "showing", "modern",
        "realistic", "documentary", "photograph", "photo", "view", "close", "wide",
        "clean", "mid", "shot", "neutral", "looking", "adult", "seated", "hands",
        "resting", "open", "single", "contains", "front", "lies", "thick", "pages",
        "fanned", "suggest", "statutory", "duty", "act", "short", "few", "boxes",
        "checked", "couple", "remain", "empty", "indicating", "missing", "wall",
        "behind", "hangs", "simple", "past", "hour", "small", "several", "daily",
        "stacked", "corner", "visually", "conveying", "reasonable", "amount", "time",
        "elapsed", "soft", "natural", "daylight", "streams", "nearby", "window",
        "casting", "gentle", "light", "across", "highlighting", "composition",
        "surface", "filling", "foreground", "providing", "contextual", "cues",
        "completeness", "request", "form", "paper", "pages", "focal", "object",
    }
    noun_terms = {
        "office", "desk", "folder", "paperwork", "document", "documents", "book",
        "law", "clipboard", "checklist", "calendar", "file", "contract", "employee",
        "workplace", "courtroom", "court", "water", "treatment", "plant", "tanks",
        "pipes", "facility", "equipment", "phone", "computer", "hiring", "interview",
        "government", "business", "factory", "vehicle", "hospital", "school",
    }
    raw_tokens = []
    for token in re.findall(r"[A-Za-z][A-Za-z-]+", str(visual_description or "")):
        raw_tokens.extend(token.casefold().replace("-", " ").split())
    scene_nouns = []
    for token in raw_tokens:
        if token not in stopwords and token in noun_terms and token not in scene_nouns:
            scene_nouns.append(token)

    topic_text = str(topic or "").casefold()
    if any(term in topic_text for term in ("امتناع", "الإدارة", "القرار الإداري", "قرار إداري")):
        topic_terms = ["government", "office", "paperwork", "documents"]
        fallback = "office paperwork documents folder"
    elif any(term in topic_text for term in ("انتهاء خدمة", "انهاء خدمة", "إنهاء خدمة", "الموظف العام", "فصل تعسفي")):
        topic_terms = ["government", "office", "personnel", "file", "employment", "documents"]
        fallback = "government office personnel file employment documents"
    elif any(term in topic_text for term in ("استجواب", "محضر تحقيق", "تحقيق إداري", "تحقيق اداري")):
        topic_terms = ["lawyer", "office", "interview", "record", "documents"]
        fallback = "lawyer office interview legal documents"
    elif any(term in topic_text for term in ("تعيين", "الوظيفة", "وظيفة")):
        topic_terms = ["office", "hiring", "employment", "documents"]
        fallback = "office hiring employment documents"
    elif any(term in topic_text for term in ("عقد", "اتفاق")):
        topic_terms = ["business", "contract", "signing", "documents"]
        fallback = "business contract documents signing"
    elif any(term in topic_text for term in ("مرفق", "محطة", "مياه")):
        topic_terms = ["public", "utility", "infrastructure", "facility"]
        fallback = "water treatment plant facility"
    else:
        topic_terms = []
        fallback = "office paperwork documents"

    ordered = []
    for token in topic_terms + scene_nouns:
        if token not in ordered:
            ordered.append(token)
    primary = " ".join(ordered[:6]).strip() or fallback
    return primary, fallback


def _stock_scene_search_query(topic: str, image_brief: str, visual_description: str, post_context: str = "") -> str:
    """Build a topic-derived stock query; never search for generic prompt boilerplate."""
    combined = " ".join(str(value or "") for value in (topic, post_context, image_brief, visual_description))
    combined = re.sub(
        r"(?i)\b(?:a|an)\s+(?:unique\s+)?(?:realistic\s+)?(?:contemporary\s+)?"
        r"(?:editorial\s+)?(?:photograph|photo|scene)\s+showing\s+this\s+specific\s+situation\s*:\s*",
        " ",
        combined,
    )
    combined = re.split(r"(?i)\b(?:no|avoid|exclude|do not include)\b", combined, maxsplit=1)[0]
    normalized = combined.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")
    translations = []
    translation_map = (
        ("ابتزاز", ("cyber extortion", "online blackmail", "threatening message", "smartphone")),
        ("رسالة تهديد", ("threatening message", "smartphone")),
        ("استجواب", ("lawyer interview room", "written statement", "legal record")),
        ("محضر تحقيق", ("investigation record", "legal documents", "office")),
        ("تحقيق اداري", ("administrative investigation", "personnel file", "office paperwork")),
        ("تحقيق إداري", ("administrative investigation", "personnel file", "office paperwork")),
        ("تحقيق", ("legal investigation record", "office paperwork", "documents")),
        ("اعتراف", ("confession",)),
        ("انتحال", ("identity theft", "impersonation")),
        ("بصم", ("fingerprint", "forensic evidence")),
        ("خصوصية", ("privacy", "personal data")),
        ("الحياة الخاصة", ("privacy", "personal data")),
        ("انتهاء الخدمة", ("government office personnel file", "employment records", "official letter")),
        ("انهاء خدم", ("government office personnel file", "employment records", "official letter")),
        ("موظف عام", ("public employee", "civil service")),
        ("امتناع الادارة", ("administrative refusal", "government office")),
        ("المرفق العام", ("public utility", "water treatment")),
        ("التراث", ("heritage building", "historic building preservation")),
        ("الاسكان", ("housing project", "urban planning")),
        ("عقد", ("contract agreement", "signed documents")),
        ("عمل", ("workplace employment",)),
        ("وظيفة", ("public employment", "civil service")),
        ("تعويض", ("compensation", "damages")),
        ("تزوير", ("document forgery", "forensic document examination")),
    )
    for marker, values in translation_map:
        if marker == "عمل":
            if re.search(r"(?<![\u0600-\u06FF])(?:ال)?عمل(?![\u0600-\u06FF])", normalized):
                translations.extend(values)
        elif marker in normalized:
            translations.extend(values)

    from free_media import _SCENE_STOPWORDS
    generic_legal_words = {
        "قانون", "القانون", "مصر", "المصري", "المصرية", "بشأن", "الموضوع",
        "حالة", "حالات", "أسباب", "اسباب", "شرح", "ضوابط", "اثر", "أثر",
        "قواعد", "معلومات", "إجراءات", "اجراءات", "المسألة", "المساله",
        "specific", "situation", "unique", "article", "editorial", "photograph",
        "photo", "scene", "showing", "topic", "legal", "content", "this",
    }
    stopwords = set(_SCENE_STOPWORDS) | generic_legal_words
    ordered = []
    for token in re.findall(r"[a-z][a-z-]{3,}|[ء-ي]{3,}", normalized):
        token = token.strip("-")
        if token and token not in stopwords and token not in ordered:
            ordered.append(token)
    query_terms = []
    for term in translations + ordered[:6]:
        if term not in query_terms:
            query_terms.append(term)
    query = " ".join(query_terms[:10]).strip()
    # Pixabay rejects search queries longer than 100 characters. Keep a
    # conservative limit while preserving the most topic-specific lead terms.
    while len(query) > 95 and len(query_terms) > 1:
        query_terms.pop()
        query = " ".join(query_terms).strip()
    if len(query) < 6:
        fallback = " ".join(re.findall(r"[ء-ي]{3,}", normalized)[:5])
        query = fallback or "document investigation public administration"
    return query


def create_legal_image(
    *,
    topic: str,
    image_brief: str,
    output_path: str,
    post_context: str = "",
    visual_description: str = "",
    api_key: str | None = None,
    cloudflare_account_id: str | None = None,
    cloudflare_api_token: str | None = None,
    aspect_ratio: str = "4:5",
    provider: str = "auto",
    known_image_hashes: set[str] | None = None,
) -> str:
    """
    Generate ONE fresh editorial image for every post.

    The image prompt is derived directly from the complete published post.
    No generic topic-only prompt, local placeholder image, or text-only
    publication fallback is allowed.
    """
    account_id = (cloudflare_account_id or "").strip()
    api_token = (cloudflare_api_token or "").strip()
    gemini_key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    visual_description = " ".join(str(visual_description or "").split()).strip()
    known_image_hashes = {str(value).strip().lower() for value in (known_image_hashes or set()) if str(value).strip()}
    if not visual_description:
        raise ImageGenerationError("A post-derived visual description is required.")

    # Give every post a stable but distinct art direction. The row-specific output
    # identity is included so two posts about related legal subjects do not collapse
    # into the same stock-looking composition.
    variation_key = hashlib.sha256(
        (str(topic) + chr(10) + str(post_context) + chr(10) + str(output_path)).encode("utf-8")
    ).hexdigest()
    composition_variants = (
        "camera: close-up evidence detail, shallow depth of field, subject fills the frame",
        "camera: three-quarter desk view, layered foreground and background, asymmetric layout",
        "camera: eye-level documentary view, strong leading lines, subject placed off-center",
        "camera: overhead flat-lay with distinct object spacing and clear visual hierarchy",
        "camera: wide environmental view with the relevant action or place as the focal point",
        "camera: low oblique angle, foreground object prominent, realistic depth and perspective",
        "camera: side-lit editorial photograph, diagonal composition, tactile material details",
        "camera: medium shot with contextual surroundings and one unmistakable topic-specific focal object",
    )
    variation_index = int(variation_key[:8], 16) % len(composition_variants)
    composition_direction = composition_variants[variation_index]
    try:
        prompt = build_editorial_image_prompt(
            topic=topic,
            post_context=post_context,
            visual_description=visual_description,
        )
        prompt += (
            chr(10) + f"COMPOSITION FORMAT: portrait {aspect_ratio}; "
            "show a clear, concrete visual representation of the specific "
            "legal problem, evidence, action, document, or consequence described "
            "in the post. Avoid generic legal clichés and unrelated decoration. "
            "No added text or labels; keep the main subject clearly framed. "
            "ABSOLUTE TYPOGRAPHY BAN: do not render letters, words, numbers, "
            "pseudo-writing, gibberish, watermarks, signage, captions, UI text, "
            "document headings, or readable marks anywhere in the image. "
            "If paper or a form is needed, show completely blank, unmarked sheets "
            "with no lines that resemble writing; use visual symbols and objects only. "
            "Keep every page turned away, out of focus, or blank. "
            "The image must look like a premium editorial photograph, not a poster or graphic."
            + chr(10) + "POST-SPECIFIC VISUAL VARIATION: " + composition_direction
            + ". This must be a genuinely distinct composition, not a recolor, "
            "crop, or near-duplicate of other legal posts. Preserve the actual "
            "topic-specific objects and action from the visual description."
            + chr(10) + "VISUAL ID: " + variation_key[:12]
        )
        # Keep the unique direction near the end while respecting provider limits.
        if len(prompt) > 2048:
            suffix = (
                chr(10) + "POST-SPECIFIC VISUAL VARIATION: " + composition_direction
                + ". Distinct composition, not a recolor, crop, or near-duplicate. "
                + "VISUAL ID: " + variation_key[:12]
            )
            prompt = prompt[:2048-len(suffix)] + suffix
    except ValueError as exc:
        raise ImageGenerationError(str(exc)) from exc
    negative_prompt = ""

    def _generate_with_pollinations() -> bytes:
        """Generate a topic-specific image through Pollinations using a server-side key."""
        if is_image_provider_blocked("pollinations"):
            raise ImageGenerationError("PROVIDER_DAILY_QUOTA_CIRCUIT_OPEN: Pollinations is blocked for the rest of the Cairo day.")
        pollinations_key = os.getenv("POLLINATIONS_API_KEY", "").strip()
        if not pollinations_key:
            raise ImageGenerationError("POLLINATIONS_API_KEY is missing; add it as a GitHub Actions secret.")
        model = os.getenv("POLLINATIONS_IMAGE_MODEL", "black-forest-labs/flux.1-schnell").strip()
        encoded_prompt = quote(prompt, safe="")
        url = f"https://gen.pollinations.ai/image/{encoded_prompt}"
        params = {"model": model, "width": width, "height": height, "nologo": "true"}
        try:
            response = requests.get(url, params=params, headers={"Authorization": f"Bearer {pollinations_key}", "Accept": "image/*"}, timeout=(10, _image_provider_timeout_seconds()))
            if not response.ok:
                error_text = str(response.text or "").casefold()
                quota_markers = ("daily quota", "daily limit", "quota exceeded", "limit reached", "rate limit", "too many requests", "resource exhausted", "insufficient_balance", "insufficient balance", "low balance", "top up", "payment required")
                if response.status_code in {402, 429} or any(marker in error_text for marker in quota_markers):
                    block_image_provider_for_day("pollinations", f"HTTP {response.status_code}: {error_text[:900]}")
                raise ImageGenerationError(f"Pollinations image request failed: HTTP {response.status_code} - {response.text[:1200]}")
            content_type = response.headers.get("content-type", "").lower()
            if not content_type.startswith("image/") or not response.content:
                raise ImageGenerationError(f"Pollinations returned no image bytes (content-type={content_type or 'missing'}).")
            return response.content
        except requests.RequestException as exc:
            raise ImageGenerationError(f"Pollinations image request error: {exc}") from exc

    def _generate_with_gemini() -> bytes:
        if is_image_provider_blocked("gemini"):
            raise ImageGenerationError("PROVIDER_DAILY_QUOTA_CIRCUIT_OPEN: Gemini is blocked for the rest of the Cairo day.")
        if not gemini_key:
            raise ImageGenerationError("GEMINI_API_KEY is missing for image fallback.")
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=gemini_key)
            model = os.getenv("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")
            import time
            last_error = None
            for attempt in range(1, 6):
                try:
                    response = client.models.generate_content(
                        model=model,
                        contents=[prompt],
                        config=types.GenerateContentConfig(
                            response_modalities=["IMAGE"],
                        ),
                    )
                    for part in getattr(response, "parts", []) or []:
                        image = part.as_image() if hasattr(part, "as_image") else None
                        if image is not None:
                            import io
                            buf = io.BytesIO()
                            image.save(buf, format="PNG")
                            return buf.getvalue()
                    raise ImageGenerationError("Gemini image response contained no image data.")
                except Exception as exc:
                    last_error = exc
                    error_text = str(exc).casefold()
                    if any(marker in error_text for marker in ("429", "resource_exhausted", "quota exceeded", "limit: 0", "daily limit", "rate limit")):
                        block_image_provider_for_day("gemini", error_text[:1200])
                        print("Gemini image quota is exhausted; circuit opened for the rest of the Cairo day and retries are skipped.")
                        break
                    if attempt < 5:
                        delay = min(5 * (2 ** (attempt - 1)), 40)
                        print(f"Transient image-generation failure; retry {attempt + 1}/5 in {delay}s: {exc}")
                        time.sleep(delay)
            raise ImageGenerationError(f"Gemini image generation failed after 5 attempts: {last_error}") from last_error
        except Exception as exc:
            raise ImageGenerationError(f"Gemini image fallback failed: {exc}") from exc

    def _generate_with_openverse() -> tuple[bytes, dict[str, str]]:
        """Fetch a scene-matched openly licensed image from Openverse."""
        from free_media import fetch_openverse_images

        query = _stock_scene_search_query(topic, image_brief, visual_description, post_context)
        scene_tokens = query.split()
        with tempfile.TemporaryDirectory(prefix="khyrat-openverse-") as temp_dir:
            temp_path = Path(temp_dir)
            assets = fetch_openverse_images([query], temp_path, per_term=5)
            if not assets:
                raise ImageGenerationError(f"Openverse returned no openly licensed scene images for: {query}")
            metadata_path = temp_path / "sources.json"
            metadata_items = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else []
            candidates = []
            for asset in assets:
                item = next((m for m in metadata_items if str(m.get("file", "")) == str(asset)), {})
                searchable = " ".join([
                    str(item.get("title", "")),
                    str(item.get("description", "")),
                    " ".join(str(tag) for tag in (item.get("tags") or [])),
                ]).casefold()
                overlap = sum(1 for token in scene_tokens if token.casefold() in searchable)
                candidates.append((overlap, asset, item))
            _score, selected_path, selected = _select_nonduplicate_image_candidate(
                candidates, known_image_hashes, width, height
            )
            image_bytes = selected_path.read_bytes()
            if not image_bytes:
                raise ImageGenerationError("Openverse returned an empty scene image.")
            license_code = str(selected.get("license", "")).lower()
            license_name = "CC BY" if license_code == "by" else "CC0" if license_code == "cc0" else "Public Domain"
            metadata = {
                "source": "Openverse",
                "title": str(selected.get("title", "")),
                "description": str(selected.get("description", "")),
                "tags": selected.get("tags", []) if isinstance(selected.get("tags", []), list) else [],
                "artist": str(selected.get("creator", "")),
                "source_page": str(selected.get("source_url", "")),
                "source_url": str(selected.get("media_url", "")),
                "license": license_name,
                "license_url": str(selected.get("license_url", "")),
                "attribution_required": "true" if license_code == "by" else "false",
                "provider_source": str(selected.get("source", "")),
                "search_query": query,
            }
            print(f"Openverse scene image selected: title={metadata['title']} license={license_name} query={query}")
            return image_bytes, metadata

    def _generate_with_wikimedia() -> tuple[bytes, dict[str, str]]:
        """Fetch a scene-matched Wikimedia Commons image with reusable CC attribution."""
        query = _stock_scene_search_query(topic, image_brief, visual_description, post_context)
        scene_tokens = query.split()
        headers = {
            "Accept": "application/json",
            "User-Agent": "KhyratLegalContentEngine/1.0 (editorial image attribution enabled)",
        }
        try:
            response = requests.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": f"{query} filetype:bitmap",
                    "gsrnamespace": 6,
                    "gsrlimit": 12,
                    "prop": "imageinfo",
                    "iiprop": "url|extmetadata",
                    "iiurlwidth": 1200,
                    "format": "json",
                },
                headers=headers,
                timeout=(15, 45),
            )
            if not response.ok:
                raise ImageGenerationError(f"Wikimedia Commons search failed: HTTP {response.status_code}")
            payload = response.json()
            pages = list((payload.get("query", {}).get("pages", {}) or {}).values())
            if not pages:
                raise ImageGenerationError(f"Wikimedia Commons returned no scene matches for: {query}")
            from free_media import _scene_metadata_matches_query
            for page in pages:
                info = (page.get("imageinfo") or [{}])[0]
                ext = info.get("extmetadata") or {}
                scene_title = str(page.get("title", ""))
                scene_description = " ".join([
                    str((ext.get("ObjectName") or {}).get("value", "")),
                    str((ext.get("ImageDescription") or {}).get("value", "")),
                ])
                if not _scene_metadata_matches_query(query, scene_title, scene_description):
                    print(f"Wikimedia scene candidate rejected before download: metadata mismatch ({scene_title[:120]}).")
                    continue
                license_name = html.unescape(re.sub(r"<[^>]+>", "", str((ext.get("LicenseShortName") or {}).get("value", "")))).strip()
                license_upper = license_name.upper()
                public_domain = "PUBLIC DOMAIN" in license_upper or license_upper == "CC0"
                cc_reuse = "CC BY" in license_upper and "SA" not in license_upper and "NC" not in license_upper and "ND" not in license_upper
                if not (public_domain or cc_reuse):
                    continue
                artist = html.unescape(re.sub(r"<[^>]+>", "", str((ext.get("Artist") or {}).get("value", "")))).strip()
                if cc_reuse and not artist:
                    continue
                image_url = info.get("thumburl") or info.get("url")
                if not image_url:
                    continue
                image_response = requests.get(
                    image_url,
                    headers={"Accept": "image/*", "User-Agent": headers["User-Agent"]},
                    timeout=(15, 60),
                )
                if not image_response.ok or not image_response.content:
                    continue
                content_type = image_response.headers.get("content-type", "").lower()
                if not content_type.startswith("image/"):
                    continue
                image_digest = _published_image_fingerprint(image_response.content, width, height) if known_image_hashes else ""
                if image_digest and image_digest in known_image_hashes:
                    print(f"Wikimedia candidate skipped because its final published fingerprint is already used: {scene_title[:120]}")
                    continue
                metadata = {
                    "source": "Wikimedia Commons",
                    "title": str(page.get("title", "")),
                    "source_page": str(info.get("descriptionurl", "")),
                    "source_url": str(info.get("url", image_url)),
                    "license": license_name,
                    "license_url": html.unescape(str((ext.get("LicenseUrl") or {}).get("value", ""))),
                    "artist": artist,
                    "attribution_required": "true" if cc_reuse else "false",
                    "search_query": query,
                }
                print(f"Wikimedia Commons scene image selected: title={metadata['title']} license={license_name}")
                return image_response.content, metadata
            raise ImageGenerationError(f"Wikimedia Commons found no downloadable image with an allowed license for: {query}")
        except requests.RequestException as exc:
            raise ImageGenerationError(f"Wikimedia Commons request error: {exc}") from exc

    def _generate_with_pixabay() -> bytes:
        """Fetch a scene-matched vertical stock photo, skipping already-published fingerprints."""
        nonlocal source_metadata
        pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
        if not pixabay_key:
            raise ImageGenerationError("PIXABAY_API_KEY is missing; add it as a GitHub Actions secret.")

        from free_media import _meaningful_scene_tokens, _scene_metadata_matches_query

        queries = list(dict.fromkeys([
            _stock_scene_search_query(topic, image_brief, visual_description, post_context),
            *_pixabay_scene_queries(topic, visual_description),
        ]))
        for query in queries:
            response = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": pixabay_key,
                    "q": query,
                    "image_type": "photo",
                    "orientation": "vertical",
                    "safesearch": "true",
                    "per_page": 20,
                    "order": "popular",
                },
                headers={"Accept": "application/json"},
                timeout=(10, 30),
            )
            if not response.ok:
                raise ImageGenerationError(
                    f"Pixabay search failed: HTTP {response.status_code} - {response.text[:500]}"
                )
            payload = response.json()
            hits = payload.get("hits", []) if isinstance(payload, dict) else []
            relevant = []
            requested_tokens = _meaningful_scene_tokens(query)
            for hit in hits:
                tags = str(hit.get("tags", "") or "")
                if not (hit.get("largeImageURL") or hit.get("webformatURL")):
                    continue
                if _pixabay_tags_violate_cast_policy(tags):
                    print(f"Pixabay candidate rejected before download: cast-policy metadata conflict ({tags[:140]}).")
                    continue
                if not _scene_metadata_matches_query(query, tags):
                    print(f"Pixabay candidate rejected before download: tag mismatch ({tags[:140]}).")
                    continue
                observed_tokens = _meaningful_scene_tokens(tags)
                score = len(requested_tokens & observed_tokens)
                relevant.append((score, hit))
            relevant.sort(key=lambda item: item[0], reverse=True)

            for _score, hit in relevant:
                image_url = hit.get("largeImageURL") or hit.get("webformatURL")
                try:
                    image_response = requests.get(
                        image_url,
                        headers={"Accept": "image/*"},
                        timeout=(10, 45),
                    )
                except requests.RequestException as exc:
                    print(f"Pixabay candidate download skipped: {exc}")
                    continue
                if not image_response.ok or not image_response.content:
                    continue
                content_type = image_response.headers.get("content-type", "").lower()
                if not content_type.startswith("image/"):
                    continue
                image_digest = _published_image_fingerprint(image_response.content, width, height) if known_image_hashes else ""
                if image_digest and image_digest in known_image_hashes:
                    print(
                        "Pixabay candidate skipped because its final published fingerprint is already used: "
                        f"image_id={hit.get('id', '')}"
                    )
                    continue

                source_metadata = {
                    "source": "Pixabay",
                    "title": str(hit.get("tags", "") or ""),
                    "source_page": str(hit.get("pageURL", "") or ""),
                    "source_url": str(image_url),
                    "license": "Pixabay Content License",
                    "artist": str(hit.get("user", "") or ""),
                    "attribution_required": "false",
                    "search_query": query,
                    "image_id": str(hit.get("id", "") or ""),
                }
                print(
                    "Pixabay unique scene image selected after metadata relevance check: "
                    f"image_id={source_metadata['image_id']} query={query!r} tags={source_metadata['title'][:160]!r}"
                )
                return image_response.content

        raise ImageGenerationError(
            "NO_UNIQUE_SCENE_IMAGE: Pixabay returned no metadata-matched image with a fingerprint "
            "different from previously published posts."
        )

    provider_preference = str(provider or "auto").strip().lower()
    if provider_preference not in {"auto", "cloudflare", "cloudflare_klein", "gemini", "pollinations", "openverse", "wikimedia", "pixabay"}:
        raise ImageGenerationError(f"Unsupported image provider preference: {provider_preference}")
    quota_provider = "cloudflare" if provider_preference == "cloudflare_klein" else provider_preference
    if quota_provider in {"cloudflare", "gemini", "pollinations"} and is_image_provider_blocked(quota_provider):
        raise ImageGenerationError(
            f"PROVIDER_DAILY_QUOTA_CIRCUIT_OPEN: {quota_provider} is blocked for the rest of the Cairo day; skipping the request."
        )
    auto_cloudflare_quota_fallback = False
    if provider_preference == "auto" and is_image_provider_blocked("cloudflare"):
        # Do not select a provider whose credential is absent. In particular,
        # Pollinations must never be chosen merely because its circuit is closed.
        auto_cloudflare_quota_fallback = True
        pollinations_key = os.getenv("POLLINATIONS_API_KEY", "").strip()
        if gemini_key and not is_image_provider_blocked("gemini"):
            provider_preference = "gemini"
        elif pollinations_key and not is_image_provider_blocked("pollinations"):
            provider_preference = "pollinations"
        else:
            provider_preference = "openverse"
        print(
            "Cloudflare daily quota circuit is open; auto mode bypasses Cloudflare "
            f"and selects the first credential-ready fallback: {provider_preference}."
        )
    cloudflare_model = (
        CLOUDFLARE_IMAGE_MODEL_KLEIN
        if provider_preference == "cloudflare_klein"
        else CLOUDFLARE_IMAGE_MODEL
    )
    endpoint = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{account_id}/ai/run/{cloudflare_model}"
        if account_id and api_token and provider_preference not in {"gemini", "pollinations", "openverse", "wikimedia", "pixabay"} else ""
    )

    if aspect_ratio == "9:16":
        # Portrait-friendly dimensions supported by common diffusion backends.
        width, height = 576, 1024
    elif aspect_ratio == "4:5":
        width, height = 1024, 1280
    else:
        raise ImageGenerationError(f"Unsupported image aspect ratio: {aspect_ratio}")
    try:
        num_steps = max(8, min(int(os.environ.get("CLOUDFLARE_IMAGE_STEPS", "25")), 25))
    except ValueError:
        num_steps = 25
    try:
        guidance = max(1.5, min(float(os.environ.get("CLOUDFLARE_IMAGE_GUIDANCE", "4.5")), 10.0))
    except ValueError:
        guidance = 4.5

    # FLUX.2 [dev] requires multipart form data, including for text-only prompts.
    # requests builds the multipart boundary automatically from the files mapping.
    request_fields = {
        "prompt": prompt,
        "guidance": str(guidance),
        "width": str(width),
        "height": str(height),
    }
    # FLUX.2 [klein] 9B has a fixed four-step inference path and rejects a steps override.
    if cloudflare_model != CLOUDFLARE_IMAGE_MODEL_KLEIN:
        request_fields["steps"] = str(num_steps)
    multipart_fields = {key: (None, value) for key, value in request_fields.items()}

    headers = {
        "Authorization": f"Bearer {api_token}",
        "Accept": "image/*",
    }

    cloudflare_error = None
    image_bytes = None
    source_metadata: dict[str, str] = {}
    if not endpoint:
        cloudflare_error = (f"{provider_preference.title()} explicitly selected." if provider_preference in {"gemini", "pollinations", "openverse", "wikimedia"} else "Cloudflare credentials unavailable.")
    else:
        import time
        for attempt in range(1, 6):
            try:
                response = requests.post(
                    endpoint,
                    headers=headers,
                    files=multipart_fields,
                    timeout=(15, _image_provider_timeout_seconds()),
                )
                if response.ok:
                    try:
                        image_bytes = _extract_image_bytes(response)
                    except ImageGenerationError as exc:
                        cloudflare_error = str(exc)
                    if image_bytes is not None:
                        break
                    # Invalid/non-image responses fall through to the Gemini
                    # provider below rather than aborting image generation.
                    break
                try:
                    error_payload = response.json()
                except ValueError:
                    error_payload = response.text
                cloudflare_error = f"HTTP {response.status_code} - {error_payload}"
                quota_text = str(error_payload).casefold()
                quota_markers = ("daily quota", "daily limit", "quota exceeded", "limit reached", "rate limit", "too many requests", "resource exhausted")
                if response.status_code == 429 or any(marker in quota_text for marker in quota_markers):
                    block_image_provider_for_day("cloudflare", f"HTTP {response.status_code}: {quota_text[:900]}")
                    print("Cloudflare quota/rate limit detected; circuit opened for the rest of the Cairo day. No Cloudflare model will be retried.")
                    break
                if response.status_code not in {408, 425, 429, 500, 502, 503, 504}:
                    break
            except requests.RequestException as exc:
                cloudflare_error = str(exc)
            if attempt < 5:
                delay = min(5 * (2 ** (attempt - 1)), 40)
                print(f"Cloudflare image service transient failure; retry {attempt + 1}/5 in {delay}s: {cloudflare_error}")
                time.sleep(delay)

    if provider_preference == "openverse":
        try:
            image_bytes, source_metadata = _generate_with_openverse()
            provider = "OPENVERSE_SCENE_STOCK"
        except Exception as openverse_error:
            if not auto_cloudflare_quota_fallback:
                raise
            print(f"Openverse scene search found no acceptable match; trying Wikimedia Commons: {openverse_error}")
            try:
                image_bytes, source_metadata = _generate_with_wikimedia()
                provider = "WIKIMEDIA_COMMONS_SCENE"
            except Exception as wikimedia_error:
                print(f"Wikimedia Commons scene search failed; trying Pixabay: {wikimedia_error}")
                try:
                    image_bytes = _generate_with_pixabay()
                    provider = "PIXABAY_SCENE_STOCK"
                except Exception as pixabay_error:
                    raise ImageGenerationError(
                        "NO_TOPIC_SPECIFIC_IMAGE: all credential-ready stock providers failed. "
                        f"Openverse={openverse_error}; Wikimedia={wikimedia_error}; Pixabay={pixabay_error}"
                    ) from pixabay_error
    elif provider_preference == "wikimedia":
        image_bytes, source_metadata = _generate_with_wikimedia()
        provider = "WIKIMEDIA_COMMONS_SCENE"
    elif provider_preference == "pixabay":
        image_bytes = _generate_with_pixabay()
        provider = "PIXABAY_SCENE_STOCK"
    elif provider_preference == "pollinations":
        # An explicitly selected Pollinations provider must either work or fail
        # visibly. Do not silently consume alternate-provider requests behind the caller.
        image_bytes = _generate_with_pollinations()
        provider = "POLLINATIONS_IMAGE_GENERATION"
    elif image_bytes is None and provider_preference in {"cloudflare", "cloudflare_klein"}:
        raise ImageGenerationError(f"Cloudflare image provider failed; try the next scene-specific provider: {cloudflare_error}")
    elif image_bytes is None and provider_preference != "gemini":
        # Pollinations is the first external fallback after Cloudflare. It receives
        # the identical post-derived prompt; no generic or unrelated stock fallback.
        print("Cloudflare image generation unavailable; trying Pollinations with the SAME post-derived prompt: " + str(cloudflare_error))
        try:
            image_bytes = _generate_with_pollinations()
            provider = "POLLINATIONS_IMAGE_GENERATION"
        except Exception as pollinations_error:
            print(f"Pollinations fallback failed; trying Gemini next: {pollinations_error}")
            try:
                image_bytes = _generate_with_gemini()
                provider = "GEMINI_IMAGE_GENERATION"
            except Exception as gemini_error:
                print(f"Gemini fallback failed; trying openly licensed Openverse imagery: {gemini_error}")
                try:
                    image_bytes, source_metadata = _generate_with_openverse()
                    provider = "OPENVERSE_SCENE_STOCK"
                except Exception as openverse_error:
                    print(f"Openverse fallback failed; trying license-checked Wikimedia Commons: {openverse_error}")
                    try:
                        image_bytes, source_metadata = _generate_with_wikimedia()
                        provider = "WIKIMEDIA_COMMONS_SCENE"
                    except Exception as wikimedia_error:
                        print(f"Wikimedia Commons fallback failed; trying scene-matched Pixabay: {wikimedia_error}")
                        try:
                            image_bytes = _generate_with_pixabay()
                            provider = "PIXABAY_SCENE_STOCK"
                        except Exception as pixabay_error:
                            raise ImageGenerationError(
                                "NO_TOPIC_SPECIFIC_IMAGE: all external scene-specific providers failed; "
                                "local/generated placeholder artwork is disabled. "
                                f"Cloudflare={cloudflare_error}; Pollinations={pollinations_error}; Gemini={gemini_error}; "
                                f"Openverse={openverse_error}; Wikimedia={wikimedia_error}; Pixabay={pixabay_error}"
                            ) from pixabay_error
    elif image_bytes is None:
        try:
            image_bytes = _generate_with_gemini()
            provider = "GEMINI_IMAGE_GENERATION"
        except Exception as gemini_error:
            print(f"Gemini image generation failed; trying openly licensed Openverse imagery: {gemini_error}")
            try:
                image_bytes, source_metadata = _generate_with_openverse()
                provider = "OPENVERSE_SCENE_STOCK"
            except Exception as openverse_error:
                print(f"Openverse fallback failed; trying license-checked Wikimedia Commons: {openverse_error}")
                try:
                    image_bytes, source_metadata = _generate_with_wikimedia()
                    provider = "WIKIMEDIA_COMMONS_SCENE"
                except Exception as wikimedia_error:
                    print(f"Wikimedia Commons fallback failed; trying scene-matched Pixabay: {wikimedia_error}")
                    try:
                        image_bytes = _generate_with_pixabay()
                        provider = "PIXABAY_SCENE_STOCK"
                    except Exception as pixabay_error:
                        raise ImageGenerationError("Gemini, Openverse, Wikimedia and Pixabay image providers failed. " f"Gemini={gemini_error}; Openverse={openverse_error}; Wikimedia={wikimedia_error}; Pixabay={pixabay_error}") from pixabay_error
    else:
        provider = "DIRECT_CLOUDFLARE_KLEIN" if cloudflare_model == CLOUDFLARE_IMAGE_MODEL_KLEIN else "DIRECT_CLOUDFLARE"
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(image_bytes)

    if not output.exists() or output.stat().st_size == 0:
        raise ImageGenerationError("Generated image file is empty.")

    # FLUX returns a square canvas; crop to the requested Reel portrait ratio.
    try:
        with Image.open(output) as generated:
            portrait = ImageOps.fit(
                generated.convert("RGB"),
                (width, height),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.45),
            )
            portrait.save(output, format="JPEG", quality=94, optimize=True)
    except Exception as exc:
        raise ImageGenerationError(f"Could not normalize generated image to portrait format: {exc}") from exc

    brand_published_image(str(output))
    image_sha256 = hashlib.sha256(output.read_bytes()).hexdigest()
    prompt_sha256 = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    provider_model = (
        os.getenv("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")
        if provider == "GEMINI_IMAGE_GENERATION"
        else "openverse-scene-search" if provider == "OPENVERSE_SCENE_STOCK"
        else "wikimedia-commons-scene-search" if provider == "WIKIMEDIA_COMMONS_SCENE"
        else "pixabay-scene-search" if provider == "PIXABAY_SCENE_STOCK"
        else "pixabay-editorial-stock" if provider == "PIXABAY_LEGAL_STOCK"
        else os.getenv("POLLINATIONS_IMAGE_MODEL", "black-forest-labs/flux.1-schnell")
        if provider == "POLLINATIONS_IMAGE_GENERATION"
        else CLOUDFLARE_IMAGE_MODEL_KLEIN if provider == "DIRECT_CLOUDFLARE_KLEIN"
        else CLOUDFLARE_IMAGE_MODEL
    )
    provenance = {
        "topic": str(topic or ""),
        "provider": provider,
        "model": provider_model,
        "prompt": prompt,
        "prompt_sha256": prompt_sha256,
        "image_sha256": image_sha256,
        "image_path": str(output),
        "visual_description": visual_description,
        "aspect_ratio": aspect_ratio,
        "width": width,
        "height": height,
        "qa_decision": "PENDING",
        "source_metadata": source_metadata,
    }
    provenance_path = output.with_suffix(output.suffix + ".provenance.json")
    provenance_path.write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"Fresh post-derived editorial image generated: provider={provider} "
        f"model={provider_model} image_sha256={image_sha256} path={output}"
    )
    print(f"Image provenance saved: {provenance_path}")
    print(f"Generated image size: {output.stat().st_size} bytes")
    return str(output)

