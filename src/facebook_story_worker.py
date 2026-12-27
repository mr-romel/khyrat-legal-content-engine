from __future__ import annotations

import hashlib
import io
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

from config import load_facebook_engagement_config
from sheets import create_service, get_values, row_to_dict

CAIRO = ZoneInfo("Africa/Cairo")
QUEUE_SHEET = "Facebook Story Queue"
QUEUE_HEADERS = [
    "event_key", "source_type", "source_id", "source_row", "topic", "image_url",
    "published_at", "story_number", "scheduled_at", "status", "story_id",
    "photo_id", "attempts", "last_error", "updated_at", "comment_scheduled_at", "comment_status", "comment_id", "comment_attempts", "comment_error",
]
GRAPH_VERSION = os.getenv("FACEBOOK_GRAPH_VERSION", "26.0").strip().lstrip("v")
STORY_OFFSETS_HOURS = (2,)  # One Story per source; prevents excessive publishing.
MAX_ATTEMPTS = 3
MAX_SOURCES_PER_RUN = 200
OUTPUT_DIR = Path("generated/facebook_stories")


def _now():
    return datetime.now(CAIRO)


def _parse_datetime(value: str):
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CAIRO)
    return parsed.astimezone(CAIRO)


def _normalize_topic(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:160] or "المعلومة القانونية"


def _question_set(topic: str):
    t = topic.casefold()
    if any(x in t for x in ("تصوير", "خصوصية", "ابتزاز", "تهديد", "انتحال", "تسجيل")):
        return (
            "قبل أي تصرف، هل تحتفظ بالدليل الرقمي؟",
            "لو اتعرضت للموقف ده، هتبدأ بتوثيق الواقعة ولا بمواجهة الطرف الآخر؟",
            "إيه أهم سؤال محتاج إجابة عنه في حماية الخصوصية؟",
        )
    if any(x in t for x in ("عمل", "عامل", "موظف", "أجر", "فصل", "استقالة")):
        return (
            "هل بتحتفظ بنسخة مكتوبة من حقوقك ومستحقاتك؟",
            "لو حصل خلاف في العمل، تبدأ بطلب إثبات مكتوب ولا بتقديم شكوى؟",
            "إيه أكتر نقطة محتاج تعرفها عن حقوق العامل؟",
        )
    if any(x in t for x in ("إيجار", "ايجار", "مؤجر", "مستأجر")):
        return (
            "قبل أي إجراء في الإيجار، هل راجعت العقد والإيصالات؟",
            "لو حصل خلاف، تبدأ بمراجعة العقد ولا بإثبات المراسلات؟",
            "إيه أكتر بند في عقد الإيجار محتاج توضيح؟",
        )
    if any(x in t for x in ("عقد", "شركة", "شريك", "شيك", "إيصال", "ايصال")):
        return (
            "قبل التوقيع، هل بتراجع الالتزامات والجزاءات؟",
            "لو ظهر خلاف، أول حاجة تراجعها العقد ولا المستندات المؤيدة؟",
            "إيه البند اللي شايف إنه لازم يتراجع بدقة؟",
        )
    return (
        "قبل اتخاذ أي خطوة قانونية، هل بتجمع المستندات الأول؟",
        "في موقف زي ده، تبدأ بطلب المشورة ولا بمراجعة المستندات؟",
        "إيه أكتر جزئية محتاج نشرحها بشكل عملي؟",
    )


def _queue_sheet(service, spreadsheet_id: str):
    meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id, fields="sheets.properties").execute()
    exists = any(str(x.get("properties", {}).get("title", "")).strip() == QUEUE_SHEET for x in meta.get("sheets", []))
    if not exists:
        service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [{"addSheet": {"properties": {"title": QUEUE_SHEET}}}]},
        ).execute()
    current = get_values(service, spreadsheet_id, f"'{QUEUE_SHEET}'!A1:T1")
    if not current or current[0][:len(QUEUE_HEADERS)] != QUEUE_HEADERS:
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"'{QUEUE_SHEET}'!A1:T1",
            valueInputOption="RAW",
            body={"values": [QUEUE_HEADERS]},
        ).execute()


def _read_queue(service, spreadsheet_id: str):
    values = get_values(service, spreadsheet_id, f"'{QUEUE_SHEET}'!A1:T")
    return [dict(zip(QUEUE_HEADERS, (list(row) + [""] * len(QUEUE_HEADERS))[:len(QUEUE_HEADERS)])) for row in values[1:]]


def _append_queue(service, spreadsheet_id: str, item: dict):
    service.spreadsheets().values().append(
        spreadsheetId=spreadsheet_id,
        range=f"'{QUEUE_SHEET}'!A:T",
        valueInputOption="RAW",
        insertDataOption="INSERT_ROWS",
        body={"values": [[item.get(k, "") for k in QUEUE_HEADERS]]},
    ).execute()


def _update_queue(service, spreadsheet_id: str, row_number: int, item: dict):
    current = get_values(service, spreadsheet_id, f"'{QUEUE_SHEET}'!A{row_number}:T{row_number}")
    row = list(current[0]) if current else []
    row += [""] * (len(QUEUE_HEADERS) - len(row))
    for key, value in item.items():
        if key in QUEUE_HEADERS:
            row[QUEUE_HEADERS.index(key)] = str(value or "")
    service.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=f"'{QUEUE_SHEET}'!A{row_number}:T{row_number}",
        valueInputOption="RAW",
        body={"values": [row]},
    ).execute()


def _graph_get(version: str, path: str, token: str, params: dict | None = None):
    query = dict(params or {})
    query["access_token"] = token
    response = requests.get(f"https://graph.facebook.com/v{version}/{path.lstrip('/')}", params=query, timeout=60)
    try:
        payload = response.json()
    except ValueError:
        payload = {"raw": response.text[:800]}
    if not response.ok or payload.get("error"):
        error = payload.get("error", {})
        raise RuntimeError(f"GRAPH_GET_FAILED HTTP {response.status_code} code={error.get('code')} subcode={error.get('error_subcode')} message={error.get('message') or payload}")
    return payload


def _cleanup_story_queue(service, spreadsheet_id: str, queue: list[dict], cfg: dict):
    """Delete only photo objects uploaded by this worker and batch queue writes."""
    token, version = cfg["facebook_page_access_token"], cfg["facebook_graph_version"]
    deleted = cancelled = manual_review = 0
    pending_updates = []

    for row_number, item in enumerate(queue, start=2):
        status = str(item.get("status", "")).strip().upper()
        changes = None

        if status == "PUBLISHED":
            # /photo_stories returns both post_id and photo_id. The Photo node is
            # the supported deletion target; the Story post_id is not interchangeable.
            target_id = str(item.get("photo_id", "")).strip()
            if not target_id:
                changes = {
                    "status": "MANUAL_REVIEW",
                    "last_error": "Published Story has no photo_id; safe API deletion cannot be attempted.",
                    "updated_at": _now().isoformat(),
                }
                manual_review += 1
            else:
                try:
                    response = requests.delete(
                        _graph_url(version, target_id),
                        params={"access_token": token},
                        timeout=90,
                    )
                    try:
                        payload = response.json()
                    except ValueError:
                        payload = {"raw": response.text[:500]}
                    if not response.ok or not isinstance(payload, dict) or payload.get("error") or payload.get("success") is not True:
                        error = payload.get("error", {}) if isinstance(payload, dict) else {}
                        raise RuntimeError(
                            f"HTTP {response.status_code} code={error.get('code')} "
                            f"message={error.get('message') or payload}"
                        )
                    changes = {
                        "status": "DELETED",
                        "last_error": "",
                        "updated_at": _now().isoformat(),
                    }
                    deleted += 1
                    print(f"FACEBOOK_STORY_DELETE_CONFIRMED photo_id={target_id}")
                except Exception as exc:
                    changes = {
                        "status": "MANUAL_REVIEW",
                        "last_error": f"Photo deletion not confirmed for {target_id}: {type(exc).__name__}: {exc}"[:1200],
                        "updated_at": _now().isoformat(),
                    }
                    manual_review += 1
                    print(f"FACEBOOK_STORY_DELETE_UNCONFIRMED photo_id={target_id} error={type(exc).__name__}: {exc}")
        elif status not in {"DELETED", "CANCELLED", "MANUAL_REVIEW"}:
            changes = {
                "status": "CANCELLED",
                "last_error": "Legacy Facebook Story queue cancelled during clean restart.",
                "updated_at": _now().isoformat(),
            }
            cancelled += 1

        if changes:
            row = [str(item.get(key, "") or "") for key in QUEUE_HEADERS]
            for key, value in changes.items():
                row[QUEUE_HEADERS.index(key)] = str(value or "")
            pending_updates.append({
                "range": f"'{QUEUE_SHEET}'!A{row_number}:T{row_number}",
                "values": [row],
            })

    # One Sheets write for the entire cleanup prevents the previous 60 writes/minute
    # quota failure caused by one read + one write for every queue row.
    if pending_updates:
        body = {"valueInputOption": "RAW", "data": pending_updates}
        for attempt in range(5):
            try:
                service.spreadsheets().values().batchUpdate(
                    spreadsheetId=spreadsheet_id,
                    body=body,
                ).execute()
                break
            except Exception as exc:
                message = str(exc)
                is_rate_limited = "429" in message or "RATE_LIMIT_EXCEEDED" in message or "Quota exceeded" in message
                if not is_rate_limited or attempt == 4:
                    raise
                import time
                time.sleep(2 ** (attempt + 1))

    print(
        "FACEBOOK_STORY_CLEANUP_COMPLETE "
        f"deleted={deleted} cancelled={cancelled} manual_review={manual_review} "
        f"queue_rows_updated={len(pending_updates)}"
    )

def _page_feed_events(cfg: dict):
    page_id, token, version = cfg["facebook_page_id"], cfg["facebook_page_access_token"], cfg["facebook_graph_version"]
    payload = _graph_get(version, f"{page_id}/feed", token, {
        "limit": 50,
        "fields": "id,message,created_time,permalink_url,is_published,full_picture,attachments{media_type,type,url,title,description,media{image{src}},target,subattachments{media{image{src}}}}",
    })
    events = []
    for post in payload.get("data", []):
        if post.get("is_published") is False:
            continue
        post_id = str(post.get("id", "")).strip()
        published_at = _parse_datetime(post.get("created_time", ""))
        if not post_id or not published_at:
            continue
        attachment = ((post.get("attachments") or {}).get("data") or [{}])[0]
        media = attachment.get("media") or {}
        image = media.get("image") or {}
        image_url = str(image.get("src") or post.get("full_picture") or "").strip()
        if not image_url:
            subattachments = (attachment.get("subattachments") or {}).get("data") or []
            for subattachment in subattachments:
                sub_media = subattachment.get("media") or {}
                sub_image = sub_media.get("image") or {}
                image_url = str(sub_image.get("src") or "").strip()
                if image_url:
                    break
        if image_url and not image_url.startswith("https://"):
            image_url = ""
        message = str(post.get("message", "") or "")
        topic = _normalize_topic(message[:160] or attachment.get("title") or attachment.get("description") or "منشور قانوني")
        permalink = str(post.get("permalink_url", "") or "").lower()
        media_type = str(attachment.get("media_type", "") or attachment.get("type", "")).lower()
        source_type = "MANUAL_REEL" if "/reel/" in permalink or "video" in media_type else "MANUAL_POST"
        events.append((source_type, post_id, 0, post_id, topic, image_url, published_at))
    return events


def _source_events(service, spreadsheet_id: str, cfg: dict, *, bootstrap: bool = False):
    # One-time bootstrap may inspect history to select exactly the five newest
    # published sources. After bootstrap, poll only the recent window; the
    # workflow runs every 15 minutes and sees both managed and manual Page posts.
    seed_cutoff = None if bootstrap else _now() - timedelta(hours=2)
    current_time = _now()
    def in_window(published_at):
        return published_at is not None and published_at <= current_time and (
            bootstrap or published_at >= seed_cutoff
        )
    values = get_values(service, spreadsheet_id, "Content!A:CB")
    values = values or [[]]
    headers = [str(x or "").strip() for x in values[0]]
    events = []
    for row_number, raw in enumerate(values[1:], start=2):
        row = row_to_dict(raw, headers)
        topic = _normalize_topic(row.get("الموضوع", ""))
        source_id = str(row.get("ID", "") or f"row-{row_number}").strip()
        image_url = str(row.get("رابط الصورة", "") or "").strip()
        if str(row.get("Facebook Status", "")).strip().upper() == "PUBLISHED":
            post_id = str(row.get("Facebook Post ID", "")).strip()
            published_at = _parse_datetime(row.get("وقت آخر تشغيل", ""))
            if post_id and in_window(published_at):
                events.append(("POST", post_id, row_number, source_id, topic, image_url, published_at))
        if str(row.get("Reel Status", "")).strip().upper() == "PUBLISHED":
            reel_id = str(row.get("Reel Facebook ID", "")).strip()
            published_at = _parse_datetime(row.get("Reel Published At", ""))
            if reel_id and in_window(published_at):
                events.append(("REEL", reel_id, row_number, source_id, topic, image_url, published_at))
    managed_post_ids = set()
    managed_reel_ids = set()
    for raw in values[1:]:
        managed = row_to_dict(raw, headers)
        managed_post_ids.add(str(managed.get("Facebook Post ID", "")).strip())
        managed_reel_ids.add(str(managed.get("Reel Facebook ID", "")).strip())
    try:
        manual_events = [event for event in _page_feed_events(cfg) if event[1] not in managed_post_ids and event[1] not in managed_reel_ids]
    except Exception as exc:
        print(f"MANUAL_PAGE_FEED_DISCOVERY_UNAVAILABLE: {str(exc)[:900]}")
        manual_events = []
    events.extend(event for event in manual_events if in_window(event[6]))
    deduplicated = {}
    for event in events:
        deduplicated[(event[0], event[1])] = event
    ordered = sorted(deduplicated.values(), key=lambda event: event[6], reverse=True)
    if bootstrap:
        ordered = ordered[:5]
        print("FACEBOOK_STORY_BOOTSTRAP_SELECTED_LAST5=" + str(len(ordered)))
    return ordered[:MAX_SOURCES_PER_RUN]


def _comment_status_for_story(story_number: int) -> str:
    return "QUEUED" if int(story_number) == 1 else "NOT_APPLICABLE"


def _seed_queue(service, spreadsheet_id: str, existing: list[dict], cfg: dict):
    # Persist a one-time bootstrap marker in the existing queue sheet. This
    # prevents the five-source historical selection from being repeated.
    marker = "SYSTEM_BOOTSTRAP_LAST5_V2"
    bootstrapped = any(str(x.get("event_key", "")) == marker for x in existing)
    sources = _source_events(service, spreadsheet_id, cfg, bootstrap=not bootstrapped)
    known = {
        str(x.get("event_key", ""))
        for x in existing
        if str(x.get("status", "")).strip().upper() not in {"DELETED", "CANCELLED"}
    }
    pending = []
    if not bootstrapped and sources:
        keep_sources = {str(event[1]) for event in sources}
        cleanup_updates = []
        for row_number, item in enumerate(existing, start=2):
            status = str(item.get("status", "")).strip().upper()
            if status in {"PUBLISHED", "BLOCKED", "DELETED", "CANCELLED", "MANUAL_REVIEW"}:
                continue
            source_id = str(item.get("source_id", "")).strip()
            story_number = int(item.get("story_number", "1") or "1")
            if source_id not in keep_sources or story_number != 1:
                row = [str(item.get(key, "") or "") for key in QUEUE_HEADERS]
                row[QUEUE_HEADERS.index("status")] = "CANCELLED"
                row[QUEUE_HEADERS.index("last_error")] = "Cancelled during one-time reset: retain only one Story for each of the five newest Page sources."
                row[QUEUE_HEADERS.index("updated_at")] = _now().isoformat()
                cleanup_updates.append({
                    "range": f"'{QUEUE_SHEET}'!A{row_number}:T{row_number}",
                    "values": [row],
                })
        if cleanup_updates:
            service.spreadsheets().values().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"valueInputOption": "RAW", "data": cleanup_updates},
            ).execute()
            print(f"FACEBOOK_STORY_LEGACY_QUEUE_CANCELLED={len(cleanup_updates)}")

    for source_type, source_id, source_row, source_key, topic, image_url, published_at in sources:
        for story_number, offset in enumerate(STORY_OFFSETS_HOURS, start=1):
            event_key = hashlib.sha256(f"{source_type}|{source_id}|{story_number}".encode("utf-8")).hexdigest()[:24]
            if event_key in known:
                continue
            scheduled = published_at + timedelta(hours=offset)
            item = {
                "event_key": event_key, "source_type": source_type, "source_id": source_id,
                "source_row": source_row, "topic": topic, "image_url": image_url,
                "published_at": published_at.isoformat(), "story_number": story_number,
                "scheduled_at": scheduled.isoformat(), "status": "QUEUED",
                "attempts": "0", "updated_at": _now().isoformat(),
                "comment_scheduled_at": (published_at + timedelta(minutes=20)).isoformat(),
                "comment_status": _comment_status_for_story(story_number), "comment_attempts": "0",
            }
            pending.append([item.get(key, "") for key in QUEUE_HEADERS])
            known.add(event_key)
    if not bootstrapped and sources:
        marker_item = {
            "event_key": marker, "source_type": "SYSTEM", "source_id": marker,
            "topic": "One-time last-five bootstrap completed", "status": "SYSTEM",
            "updated_at": _now().isoformat(),
        }
        pending.append([marker_item.get(key, "") for key in QUEUE_HEADERS])
    if pending:
        service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"'{QUEUE_SHEET}'!A:T",
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
            body={"values": pending},
        ).execute()
    print(f"FACEBOOK_STORY_QUEUE_SEEDED={len(pending)}")

def _has_raqm() -> bool:
    """Return whether Pillow has its native HarfBuzz/FriBidi text layout engine."""
    try:
        from PIL import features
        return bool(features.check("raqm"))
    except Exception:
        return False


def _rtl_text(value: str) -> str:
    """Compatibility helper for callers/tests; never pre-shape text when RAQM is active."""
    text = str(value or "")
    if _has_raqm():
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text))
    except Exception as exc:
        raise RuntimeError("Arabic shaping dependencies are unavailable; refusing to render broken Arabic.") from exc


def _font(size: int):
    candidates = (
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )
    layout = getattr(ImageFont, "Layout", None)
    layout_engine = getattr(layout, "RAQM", None) if _has_raqm() else None
    for path in candidates:
        if Path(path).is_file():
            try:
                if layout_engine is not None:
                    return ImageFont.truetype(path, size, layout_engine=layout_engine)
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    # Do not silently use Pillow's bitmap default font: it has no Arabic glyph shaping.
    raise RuntimeError("No Arabic-capable TrueType font found. Install fonts-noto-core before publishing Stories.")


def _text_bbox(draw, text: str, font):
    if _has_raqm():
        return draw.textbbox((0, 0), text, font=font, direction="rtl", language="ar")
    return draw.textbbox((0, 0), _rtl_text(text), font=font)


def _draw_text(draw, xy, text: str, *, font, fill, anchor="mt"):
    if _has_raqm():
        draw.text(xy, text, font=font, fill=fill, anchor=anchor, direction="rtl", language="ar")
    else:
        draw.text(xy, _rtl_text(text), font=font, fill=fill, anchor=anchor)


def _wrap_rtl_text(value: str, font, max_width: int) -> list[str]:
    words = str(value or "").split()
    if not words:
        return [""]
    lines, current = [], words[0]
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _text_bbox(probe, candidate, font)[2] - _text_bbox(probe, candidate, font)[0] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _draw_rtl_wrapped(draw, value: str, center: tuple[int, int], font, fill, max_width: int,
                      max_lines: int = 3, spacing: int = 18):
    lines = _wrap_rtl_text(value, font, max_width)
    while len(lines) > max_lines and getattr(font, "size", 0) > 28:
        font = _font(font.size - 2)
        lines = _wrap_rtl_text(value, font, max_width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and (_text_bbox(draw, last + "…", font)[2] - _text_bbox(draw, last + "…", font)[0]) > max_width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last + "…"
    boxes = [_text_bbox(draw, line, font) for line in lines]
    heights = [box[3] - box[1] for box in boxes]
    total_height = sum(heights) + spacing * (len(lines) - 1)
    y = center[1] - total_height // 2
    for line, height in zip(lines, heights):
        _draw_text(draw, (center[0], y), line, font=font, fill=fill, anchor="mt")
        y += height + spacing

def _render_story(image_url: str, topic: str, question: str, story_number: int, source_type: str = "POST") -> Path:
    width, height = 1080, 1920
    source = None
    if image_url.startswith("https://"):
        try:
            response = requests.get(image_url, timeout=45, headers={"User-Agent": "KhyratLegalStoryWorker/1.0"})
            response.raise_for_status()
            source = Image.open(io.BytesIO(response.content)).convert("RGB")
        except (requests.RequestException, OSError, ValueError):
            # Stale/missing source artwork must not block a scheduled Story.
            source = None

    if source is not None:
        scale = max(width / source.width, height / source.height)
        resized = source.resize((int(source.width * scale), int(source.height * scale)), Image.Resampling.LANCZOS)
        left = (resized.width - width) // 2
        top = (resized.height - height) // 2
        canvas = resized.crop((left, top, left + width, top + height)).convert("RGBA")
    else:
        # Use the branded legal background when no usable source image exists.
        canvas = Image.new("RGBA", (width, height), (8, 36, 62, 255))
        draw_bg = ImageDraw.Draw(canvas)
        for y in range(height):
            shade = int(24 + 50 * y / height)
            draw_bg.line((0, y, width, y), fill=(5, shade, 78, 255))
        draw_bg.ellipse((700, 260, 1250, 810), outline=(220, 177, 83, 90), width=8)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pixels = overlay.load()
    for y in range(850, height):
        alpha = int(205 * ((y - 850) / (height - 850)))
        for x in range(width):
            pixels[x, y] = (5, 22, 42, alpha)
    canvas = Image.alpha_composite(canvas, overlay)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((64, 96, 1016, 250), radius=42, fill=(8, 36, 62, 225), outline=(220, 177, 83, 255), width=3)
    _draw_rtl_wrapped(draw, "اسأل محمود | معلومة قانونية", (540, 172), _font(42), "white", 850, max_lines=1)
    _draw_rtl_wrapped(draw, topic, (540, 1320), _font(46), (242, 205, 126), 900, max_lines=2, spacing=14)
    draw.rounded_rectangle((72, 1410, 1008, 1700), radius=44, fill=(255, 255, 255, 242))
    _draw_rtl_wrapped(draw, question, (540, 1555), _font(50), (8, 36, 62), 820, max_lines=3, spacing=22)
    prompt = (("شاهد الريل على الصفحة" if source_type in {"REEL", "MANUAL_REEL"} else "شوف المنشور على الصفحة") if story_number < 3 else "تابع الصفحة لمزيد من التوضيح")
    _draw_text(draw, (540, 1790), prompt, font=_font(34), fill="white", anchor="mm")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    target = OUTPUT_DIR / f"story-{hashlib.sha256((topic + question).encode()).hexdigest()[:16]}.jpg"
    canvas.convert("RGB").save(target, "JPEG", quality=90, optimize=True)
    return target


def _graph_url(version: str, object_id: str, edge: str = ""):
    suffix = f"/{edge.lstrip('/')}" if edge else ""
    return f"https://graph.facebook.com/v{version}/{object_id}{suffix}"


def _publish_photo_story(*, page_id: str, token: str, version: str, image_path: Path):
    with image_path.open("rb") as handle:
        upload = requests.post(
            _graph_url(version, page_id, "photos"),
            data={"access_token": token, "published": "false"},
            files={"source": (image_path.name, handle, "image/jpeg")},
            timeout=180,
        )
    if not upload.ok:
        raise RuntimeError(f"PHOTO_STORY_UPLOAD_FAILED HTTP {upload.status_code}: {upload.text[:1200]}")
    photo_id = str(upload.json().get("id", "")).strip()
    if not photo_id:
        raise RuntimeError(f"PHOTO_STORY_UPLOAD_MISSING_ID: {upload.text[:500]}")
    publish = requests.post(
        _graph_url(version, page_id, "photo_stories"),
        data={"access_token": token, "photo_id": photo_id},
        timeout=90,
    )
    if not publish.ok:
        raise RuntimeError(f"PHOTO_STORY_PUBLISH_FAILED HTTP {publish.status_code}: {publish.text[:1200]}")
    payload = publish.json()
    story_id = str(payload.get("post_id") or payload.get("id") or "").strip()
    if not story_id:
        raise RuntimeError(f"PHOTO_STORY_PUBLISH_MISSING_ID: {payload}")
    return photo_id, story_id


def _publish_first_comment(*, source_id: str, topic: str, page_id: str, token: str, version: str):
    comments = _graph_get(version, f"{source_id}/comments", token, {
        "limit": 100, "filter": "stream", "fields": "id,message,from{id,name}",
    }).get("data", [])
    for comment in comments:
        author = comment.get("from") or {}
        if str(author.get("id", "")).strip() == str(page_id).strip():
            return "SKIPPED_EXISTING", str(comment.get("id", "")).strip()
    question = _question_set(topic)[0]
    message = f"سؤال للنقاش: {question}\nشاركنا رأيك أو سؤالك في التعليقات، وهنوضح النقاط القانونية العامة."
    response = requests.post(
        _graph_url(version, source_id, "comments"),
        data={"access_token": token, "message": message},
        timeout=90,
    )
    if not response.ok:
        raise RuntimeError(f"FIRST_COMMENT_PUBLISH_FAILED HTTP {response.status_code}: {response.text[:1000]}")
    comment_id = str(response.json().get("id", "")).strip()
    if not comment_id:
        raise RuntimeError(f"FIRST_COMMENT_PUBLISH_MISSING_ID: {response.text[:500]}")
    return "PUBLISHED", comment_id


def run():
    cfg = load_facebook_engagement_config()
    service = create_service(cfg["service_account_info"])
    spreadsheet_id = cfg["sheet_id"]
    _queue_sheet(service, spreadsheet_id)
    queue = _read_queue(service, spreadsheet_id)
    if os.getenv("FACEBOOK_STORY_CLEANUP_ONLY", "").strip().lower() == "true":
        _cleanup_story_queue(service, spreadsheet_id, queue, cfg)
        return
    _seed_queue(service, spreadsheet_id, queue, cfg)
    queue = _read_queue(service, spreadsheet_id)
    # Recover queue rows that an earlier worker incorrectly marked BLOCKED
    # when Meta returned a transient "service temporarily unavailable" error.
    for sheet_row, item in enumerate(queue, start=2):
        if str(item.get("status", "")).upper() != "BLOCKED":
            continue
        previous_error = str(item.get("last_error", "")).lower()
        if "temporarily unavailable" in previous_error or "story creation failed, please retry" in previous_error:
            _update_queue(service, spreadsheet_id, sheet_row, {
                "status": "FAILED",
                "last_error": "Requeued after transient Meta Story service outage.",
                "updated_at": _now().isoformat(),
            })
            print(f"FACEBOOK_STORY_TRANSIENT_BLOCK_REQUEUED source={item.get('source_id', '')}")
    queue = _read_queue(service, spreadsheet_id)
    now = _now()
    processed = 0
    for sheet_row, item in enumerate(queue, start=2):
        if processed >= 1:
            break
        source_id = str(item.get("source_id", "")).strip()
        comment_status = str(item.get("comment_status", "")).upper()
        comment_attempts = int(item.get("comment_attempts", "0") or "0")
        comment_due = _parse_datetime(item.get("comment_scheduled_at", ""))
        if source_id and comment_status not in {"PUBLISHED", "SKIPPED_EXISTING", "BLOCKED"} and comment_due and comment_due <= now and comment_attempts < MAX_ATTEMPTS:
            try:
                result_status, comment_id = _publish_first_comment(
                    source_id=source_id, topic=_normalize_topic(item.get("topic", "")),
                    page_id=cfg["facebook_page_id"], token=cfg["facebook_page_access_token"],
                    version=cfg["facebook_graph_version"],
                )
                _update_queue(service, spreadsheet_id, sheet_row, {
                    "comment_status": result_status, "comment_id": comment_id,
                    "comment_attempts": comment_attempts + 1, "comment_error": "",
                    "updated_at": now.isoformat(),
                })
                print(f"FACEBOOK_FIRST_COMMENT_{result_status} source={source_id} id={comment_id}")
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"[:1200]
                blocked = "HTTP 400" in message or "permission" in message.lower() or "HTTP 403" in message
                _update_queue(service, spreadsheet_id, sheet_row, {
                    "comment_status": "BLOCKED" if blocked else "FAILED",
                    "comment_attempts": comment_attempts + 1, "comment_error": message,
                    "updated_at": now.isoformat(),
                })
                print(f"FACEBOOK_FIRST_COMMENT_FAILED source={source_id} blocked={blocked} error={message}")
            processed += 1
        status = str(item.get("status", "")).upper()
        if status in {"PUBLISHED", "BLOCKED"}:
            continue
        attempts = int(item.get("attempts", "0") or "0")
        scheduled = _parse_datetime(item.get("scheduled_at", ""))
        if not scheduled or scheduled > now or attempts >= MAX_ATTEMPTS:
            continue
        story_number = int(item.get("story_number", "1") or "1")
        topic = _normalize_topic(item.get("topic", ""))
        questions = _question_set(topic)
        question = questions[max(0, min(2, story_number - 1))]
        try:
            image_path = _render_story(item.get("image_url", ""), topic, question, story_number, str(item.get("source_type", "POST")).upper())
            photo_id, story_id = _publish_photo_story(
                page_id=cfg["facebook_page_id"],
                token=cfg["facebook_page_access_token"],
                version=cfg["facebook_graph_version"],
                image_path=image_path,
            )
            _update_queue(service, spreadsheet_id, sheet_row, {
                "status": "PUBLISHED", "photo_id": photo_id, "story_id": story_id,
                "attempts": attempts + 1, "last_error": "", "updated_at": now.isoformat(),
            })
            print(f"FACEBOOK_STORY_PUBLISHED type={item.get('source_type')} source={item.get('source_id')} story={story_number} id={story_id}")
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"[:1400]
            # Meta sometimes wraps a transient Story service outage in HTTP 400.
            # Do not permanently block the queue item for code=2/subcode=1363141.
            transient_story_outage = (
                "temporarily unavailable" in message.lower()
                or "story creation failed, please retry" in message.lower()
                or '"code":2' in message.replace(" ", "")
                or '"error_subcode":1363141' in message.replace(" ", "")
                or "HTTP 429" in message
                or "HTTP 5" in message
            )
            blocked = (
                not transient_story_outage
                and (
                    "PHOTO_STORY_PUBLISH_FAILED HTTP 400" in message
                    or "Unsupported post request" in message
                    or "permission" in message.lower()
                    or "HTTP 403" in message
                )
            )
            _update_queue(service, spreadsheet_id, sheet_row, {
                "status": "BLOCKED" if blocked else "FAILED",
                "attempts": attempts + 1, "last_error": message, "updated_at": now.isoformat(),
            })
            print(f"FACEBOOK_STORY_FAILED source={item.get('source_id')} story={story_number} blocked={blocked} error={message}")
        processed += 1
    print(f"FACEBOOK_STORY_WORKER_COMPLETE processed={processed}")


if __name__ == "__main__":
    run()
