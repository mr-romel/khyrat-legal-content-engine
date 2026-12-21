from __future__ import annotations

import base64, html, json, os, re, hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from blogger_editor import prepare_article

BLOGGER_SCOPE = "https://www.googleapis.com/auth/blogger"
DEFAULT_BLOG_URL = "https://askmahmoudkhyrat.blogspot.com/"
FACEBOOK_URL = "https://www.facebook.com/AskMahmoudNow"
LINKEDIN_URL = "https://www.linkedin.com/in/mahmoud-khyrat"
YOUTUBE_URL = "https://www.youtube.com/channel/UCc6NY-Y6w7can5GdTtLVtMA"
BLOGGER_URL = "https://askmahmoudkhyrat.blogspot.com/"
WHATSAPP_URL = "https://wa.me/201022718375"
SUGGEST_URL = "https://suggestqueries.google.com/complete/search"

class BloggerPublishError(RuntimeError): pass

def _clean(v: Any) -> str: return " ".join(str(v or "").strip().split())


def build_blogger_post_payload(title: str, content: str, labels: list[str]) -> dict[str, Any]:
    return {
        "title": str(title or "").strip(),
        "content": str(content or ""),
        "labels": list(labels or []),
    }


def normalize_blogger_labels(values: list[Any], *, max_total_bytes: int = 180, max_labels: int = 4) -> list[str]:
    """Return unique Blogger labels within a conservative UTF-8 byte budget."""
    labels: list[str] = []
    seen: set[str] = set()
    total_bytes = 0
    for raw in values or []:
        label = re.sub(r"[\r\n,]+", " ", _clean(raw))
        label = re.sub(r"\s+", " ", label).strip()[:40].strip()
        key = label.casefold()
        if not label or key in seen:
            continue
        addition = len(label.encode("utf-8")) + (1 if labels else 0)
        if total_bytes + addition > max_total_bytes:
            continue
        labels.append(label)
        seen.add(key)
        total_bytes += addition
        if len(labels) >= max_labels:
            break
    return labels

_EDITORIAL_META_RE = re.compile(
    r"(?:زاوية\s*(?:المحتوى|المقال|أخرى|جديدة)?|الهدف(?:\s*من\s*المحتوى)?|pillar|objective|hook|cta|"
    r"check[ -]?list|نوع\s*المحتوى|خطة\s*المحتوى|الجمهور\s*المستهدف|تعليمات\s*الصياغة)",
    re.IGNORECASE,
)
# These are drafting/process instructions, not reader-facing legal content.
_AI_LEAK_RE = re.compile(
    r"(?:المطلوب\s+(?:كتابة|صياغة|مقال)|لا\s+تذكر\s+أرقام\s+مواد|"
    r"ما\s+لم\s+تكن\s+موجودة\s+صراحة\s+في\s+المصادر|يتم\s+مراجعة\s+كل\s+المقالات|"
    r"أنا\s+ذكاء\s+اصطناعي|تعليمات\s+(?:للكاتب|للنموذج|الصياغة)|اكتب\s+(?:مقال|محتوى)|"
    r"قم\s+ب(?:كتابة|صياغة)|صياغة\s+الذكاء\s+الاصطناعي|التأليف\s+(?:الآلي|باستخدام)|"
    r"المصادر\s+المقدمة|حزمة\s+البحث|return\s+json|system\s+prompt|seo\s+requirements|"
    r"write\s+(?:an\s+)?article|drafting\s+instructions|as\s+an\s+ai|"
    r"based\s+on\s+the\s+provided\s+(?:content|material)|content\s+angle)",
    re.IGNORECASE,
)

def _strip_editorial_metadata(text: str) -> str:
    value = str(text or "")
    # Remove full instruction lines/sentences so no fragments of a prompt reach readers.
    instruction = (
        r"(?:المطلوب\s+(?:كتابة|صياغة|مقال)|لا\s+تذكر\s+أرقام\s+مواد|"
        r"ما\s+لم\s+تكن\s+موجودة\s+صراحة\s+في\s+المصادر|يتم\s+مراجعة\s+كل\s+المقالات|"
        r"أنا\s+ذكاء\s+اصطناعي|تعليمات\s+(?:للكاتب|للنموذج|الصياغة)|اكتب\s+(?:مقال|محتوى)|"
        r"قم\s+ب(?:كتابة|صياغة)|صياغة\s+الذكاء\s+الاصطناعي|التأليف\s+(?:الآلي|باستخدام)|"
        r"المصادر\s+المقدمة|حزمة\s+البحث|return\s+json|system\s+prompt|seo\s+requirements|"
        r"write\s+(?:an\s+)?article|drafting\s+instructions|as\s+an\s+ai|"
        r"based\s+on\s+the\s+provided\s+(?:content|material)|content\s+angle)"
    )
    value = re.sub(
        rf"[^.!؟\n]*(?:{instruction})[^.!؟\n]*(?:[.!؟]|$)",
        " ",
        value,
        flags=re.IGNORECASE,
    )
    value = _EDITORIAL_META_RE.sub("", value)
    value = re.sub(r"(?im)^\s*(?:system|user|assistant|prompt|instructions?)\s*[:：].*$", " ", value)
    value = re.sub(r"(?im)^\s*(?:[-*•]\s*)?(?:اكتب|قم بكتابة|تعليمات الصياغة|المطلوب|هدف المقال|زاوية المحتوى)\s*[:：].*$", " ", value)
    value = re.sub(r"\s{2,}", " ", value)
    return value.strip()

def _has_editorial_leak(text: str) -> bool:
    return bool(_AI_LEAK_RE.search(str(text or "")))

def _article_copy(article: dict[str, Any]) -> dict[str, Any]:
    out = dict(article or {})
    out["title"] = _strip_editorial_metadata(out.get("title", ""))
    out["lead"] = _strip_editorial_metadata(out.get("lead", ""))
    for key in ("meta_description", "excerpt"):
        out[key] = _strip_editorial_metadata(out.get(key, ""))
    sections = []
    for item in out.get("sections", []) if isinstance(out.get("sections"), list) else []:
        if isinstance(item, dict):
            sections.append({"heading": _strip_editorial_metadata(item.get("heading", "")),
                             "body": _strip_editorial_metadata(item.get("body", ""))})
    out["sections"] = sections
    faq = []
    for item in out.get("faq", []) if isinstance(out.get("faq"), list) else []:
        if isinstance(item, dict):
            faq.append({"question": _strip_editorial_metadata(item.get("question", "")),
                        "answer": _strip_editorial_metadata(item.get("answer", ""))})
    out["faq"] = faq
    searchable = [
        out.get("title", ""), out.get("lead", ""), out.get("meta_description", ""),
        out.get("excerpt", ""),
        *(value for section in sections for value in (section.get("heading", ""), section.get("body", ""))),
        *(value for item in faq for value in (item.get("question", ""), item.get("answer", ""))),
    ]
    remaining = next((value for value in searchable if _has_editorial_leak(value)), "")
    if remaining:
        raise BloggerPublishError("Refusing to publish Blogger article: AI/editorial drafting instructions remain after sanitization.")
    if not out.get("title") or not out.get("lead") or len(sections) < 2:
        raise BloggerPublishError("Refusing to publish Blogger article after editorial cleanup: essential article fields are empty.")
    return out

def _safe_filename(v: str) -> str:
    return (re.sub(r"\s+", "_", re.sub(r"[^\w\-\u0600-\u06ff ]+", "", str(v or ""), flags=re.UNICODE).strip())[:90] or "legal_article")

def _persist_refreshed_blogger_credentials(credentials: Credentials) -> None:
    """Persist refreshed OAuth credentials to the repository secret, when configured."""
    token = os.getenv("GH_SECRET_ROTATION_TOKEN", "").strip()
    repository = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not repository:
        print("Blogger OAuth refreshed in this run; GitHub secret persistence is not configured.")
        return
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        from nacl.public import PublicKey, SealedBox

        key_response = requests.get(
            f"https://api.github.com/repos/{repository}/actions/secrets/public-key",
            headers=headers, timeout=20,
        )
        key_response.raise_for_status()
        key = key_response.json()
        encrypted = SealedBox(PublicKey(base64.b64decode(key["key"]))).encrypt(
            credentials.to_json().encode("utf-8")
        )
        response = requests.put(
            f"https://api.github.com/repos/{repository}/actions/secrets/BLOGGER_OAUTH_JSON",
            headers=headers,
            json={"encrypted_value": base64.b64encode(encrypted).decode("ascii"), "key_id": key["key_id"]},
            timeout=20,
        )
        response.raise_for_status()
        print("Blogger OAuth credentials refreshed and saved to GitHub Actions secret.")
    except Exception as exc:
        # Publishing should not be discarded just because secret persistence failed.
        # The next run will report the same issue if the refresh token itself is invalid.
        print(f"WARNING: Blogger OAuth refreshed, but GitHub secret persistence failed: {exc}")


def _credentials() -> Credentials:
    raw = os.getenv("BLOGGER_OAUTH_JSON", "").strip()
    if not raw: raise BloggerPublishError("BLOGGER_OAUTH_JSON is missing.")
    # Accept the common GitHub-secret representations without ever logging
    # the secret: raw JSON, a JSON-quoted string, or base64-encoded JSON.
    info = None
    candidates = [raw]
    # Some secret-entry paths preserve a leading shell escape or escaped JSON.
    stripped_escapes = raw.lstrip("\\\\").lstrip("\\ufeff").strip()
    if stripped_escapes and stripped_escapes != raw:
        candidates.append(stripped_escapes)
    unescaped_json = raw.replace('\\\\"', '"').replace("\\\\n", "\\n").strip()
    if unescaped_json and unescaped_json != raw:
        candidates.append(unescaped_json)
    if raw.startswith('"') and raw.endswith('"'):
        try:
            unwrapped = json.loads(raw)
            if isinstance(unwrapped, str):
                candidates.insert(0, unwrapped.strip())
        except json.JSONDecodeError:
            pass
    try:
        decoded = base64.b64decode(raw, validate=True).decode("utf-8").strip()
        if decoded:
            candidates.append(decoded)
    except Exception:
        pass
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)
            if isinstance(parsed, dict):
                info = parsed
                break
        except (json.JSONDecodeError, TypeError):
            continue
    if info is None:
        raise BloggerPublishError(
            "BLOGGER_OAUTH_JSON must contain authorized-user OAuth JSON, either raw, "
            "JSON-quoted, or base64-encoded. Secret value was not logged."
        )
    try: c = Credentials.from_authorized_user_info(info, scopes=[BLOGGER_SCOPE])
    except Exception as exc: raise BloggerPublishError(f"Invalid Blogger OAuth credentials: {exc}") from exc
    if c.expired and c.refresh_token:
        try:
            c.refresh(Request())
            _persist_refreshed_blogger_credentials(c)
        except Exception as exc:
            raise BloggerPublishError(f"Blogger OAuth refresh failed: {exc}") from exc
    if not c.valid: raise BloggerPublishError("Blogger OAuth credentials are not valid.")
    return c

def service():
    return build("blogger", "v3", credentials=_credentials(), cache_discovery=False)

def upload_blogger_image(image_path: str) -> str:
    """Upload an image to Blogger's own photo storage and return a direct URL."""
    path = Path(image_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise BloggerPublishError(f"Blogger image file is missing: {path}")
    creds = _credentials()
    token = creds.token
    size = path.stat().st_size
    filename = path.name
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    url = "https://docs.google.com/upload/blogger/photos/resumable"
    params = {"authuser": "0", "opi": "98421741"}
    payload = {"protocolVersion": "0.8", "createSessionRequest": {"fields": [
        {"external": {"name": "file", "filename": filename, "put": {}, "size": size}},
        {"inlined": {"name": "title", "content": filename, "contentType": "text/plain"}},
        {"inlined": {"name": "onepick_version", "content": "v2", "contentType": "text/plain"}},
        {"inlined": {"name": "onepick_host_id", "content": "10", "contentType": "text/plain"}},
        {"inlined": {"name": "onepick_host_usecase", "content": "RichEditor", "contentType": "text/plain"}},
        {"inlined": {"name": "album_mode", "content": "permanent", "contentType": "text/plain"}},
        {"inlined": {"name": "silo_id", "content": "3", "contentType": "text/plain"}},
    ]}}
    session = requests.Session()
    last_error = None
    for attempt in range(1, 6):
        try:
            headers = {"x-client-pctx": "CgcSBWjtl_cu", "x-goog-upload-command": "start",
                       "x-goog-upload-header-content-length": str(size),
                       "x-goog-upload-header-content-type": mime, "x-goog-upload-protocol": "resumable",
                       "authorization": f"Bearer {token}", "content-type": "application/x-www-form-urlencoded"}
            start = session.post(url, data=json.dumps(payload), headers=headers, params=params, timeout=60)
            if start.status_code in {401, 403} and creds.refresh_token:
                creds.refresh(Request()); token = creds.token; continue
            start.raise_for_status()
            upload_url = start.headers.get("x-goog-upload-url")
            if not upload_url:
                raise RuntimeError(f"Blogger did not return upload URL: {start.text[:1000]}")
            upload_headers = {"accept": "*/*", "content-type": mime, "origin": "https://docs.google.com",
                              "referer": "https://docs.google.com/", "user-agent": "Mozilla/5.0",
                              "x-client-pctx": "CgcSBWjtl_cu", "x-goog-upload-command": "upload, finalize",
                              "x-goog-upload-offset": "0"}
            done = session.post(upload_url, headers=upload_headers, data=path.read_bytes(), timeout=180)
            done.raise_for_status()
            info = done.json()["sessionStatus"]["additionalInfo"]["uploader_service.GoogleRupioAdditionalInfo"]
            image_url = info["completionInfo"]["customerSpecificInfo"]["url"]
            parts = image_url.rstrip("/").split("/")
            if len(parts) < 2:
                raise RuntimeError(f"Unexpected Blogger image URL: {image_url}")
            return "/".join(parts[:-1]) + "/s0/" + parts[-1]
        except Exception as exc:
            last_error = exc
            if attempt < 5:
                import time
                time.sleep(attempt)
    raise BloggerPublishError(f"Blogger image upload failed after retries: {last_error}")

def blog_id(svc, blog_url: str) -> str:
    explicit = os.getenv("BLOGGER_BLOG_ID", "").strip()
    if explicit:
        return explicit

    # The generated googleapiclient client may not expose the Blogger blogs
    # resource in some runner environments. Resolve the ID through the v3 REST
    # endpoint directly with the same authorized OAuth token.
    creds = _credentials()
    url = "https://www.googleapis.com/blogger/v3/blogs/byurl"
    params = {"url": blog_url or DEFAULT_BLOG_URL}
    try:
        response = requests.get(
            url,
            params=params,
            headers={"Authorization": f"Bearer {creds.token}"},
            timeout=30,
        )
        if response.status_code == 401 and creds.refresh_token:
            creds.refresh(Request())
            response = requests.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {creds.token}"},
                timeout=30,
            )
        response.raise_for_status()
        data = response.json()
    except Exception as exc:
        raise BloggerPublishError(f"Could not resolve Blogger blog ID: {exc}") from exc

    value = str(data.get("id", "")).strip()
    if not value:
        raise BloggerPublishError("Blogger REST API returned no blog ID.")
    return value

def _suggest(q: str) -> list[str]:
    try:
        r = requests.get(SUGGEST_URL, params={"client":"firefox","q":q,"hl":"ar","gl":"eg"}, headers={"User-Agent":"Mozilla/5.0"}, timeout=12)
        r.raise_for_status(); p = r.json()
        return [_clean(x) for x in (p[1] if isinstance(p,list) and len(p)>1 else []) if _clean(x)]
    except Exception as exc:
        print(f"Google Suggest unavailable for {q!r}: {exc}"); return []

def build_search_title(topic: str) -> tuple[str,str,list[str]]:
    topic = _clean(topic)
    if not topic: return "معلومة قانونية مهمة", "", []
    all_items=[]
    for q in [topic, f"{topic} قانون", f"{topic} مصر", f"ماذا أفعل إذا {topic}"]: all_items += _suggest(q)
    core=set(re.findall(r"[\u0600-\u06ff\w]+",topic.lower())); unique=[]; seen=set()
    for x in all_items:
        k=x.casefold()
        if k in seen or not 18 <= len(x) <= 105: continue
        seen.add(k); words=set(re.findall(r"[\u0600-\u06ff\w]+",x.lower()))
        if core & words or any(t in x for t in ("قانون","حقوق","عقد","محكمة","دعوى","إيجار","عمل")): unique.append(x)
    if unique:
        unique.sort(key=lambda x:(0 if "؟" in x else 1,-len(core & set(re.findall(r"[\u0600-\u06ff\w]+",x.lower()))),abs(len(x)-62)))
        return unique[0], unique[0], unique[:12]
    return (topic.rstrip("؟?.!،:")+"؟ أهم التفاصيل القانونية")[:110], "", []

def _seo_title(value: str, fallback: str = "معلومة قانونية مهمة") -> str:
    """Keep Blogger post titles concise for search snippets without cutting a word in half."""
    text = _clean(value) or _clean(fallback)
    if len(text) <= 60:
        return text
    cut = text[:60]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0].strip()
    return cut.rstrip("؟?.!،:؛-") or text[:60].strip()


def _tags(topic: str) -> list[str]:
    toks=[x for x in re.findall(r"[\u0600-\u06ff\w]+",_clean(topic)) if len(x)>2]
    return list(dict.fromkeys(["#قانون_مصر","#اسأل_محمود"]+["#"+x for x in toks[:4]]))[:6]

def _footer(topic: str) -> str:
    tags=" ".join(_tags(topic))
    return f'''<section style="margin-top:32px;padding:24px;border:1px solid #ddd;border-radius:12px"><h2>محتاج تعرف موقفك القانوني بشكل عملي؟</h2><p>لو عندك واقعة حقيقية، عقد، مشكلة أو إجراء قانوني، ابعت التفاصيل وخلّي تقييم الموقف القانوني يسبق الخطوة.</p><p><strong>نطاق تقديم الخدمات:</strong> متابعة القضايا والحضور والترافع في القاهرة والجيزة. والاستشارات القانونية أونلاين متاحة للأفراد والشركات في جميع محافظات مصر.</p><p><strong>للتواصل المباشر وحجز موعد:</strong><br><a href="{WHATSAPP_URL}" target="_blank" rel="noopener">واتساب: +20 102 271 8375</a><br><a href="{FACEBOOK_URL}" target="_blank" rel="noopener">صفحة اسأل محمود على فيسبوك</a><br><a href="{LINKEDIN_URL}" target="_blank" rel="noopener">لينكدإن: محمود خيرت</a><br><a href="{YOUTUBE_URL}" target="_blank" rel="noopener">قناة يوتيوب الرسمية</a><br><a href="{BLOGGER_URL}" target="_blank" rel="noopener">مدونة اسأل محمود</a><br><a href="{BLOGGER_URL.rstrip("/")}/p/blog-page_03.html" rel="author">الهوية الرسمية: محمود خيرت رجب</a></p><p>الاستفسار الأولي مجاني، أما الاستشارة التفصيلية ومراجعة المستندات فتُحدد أتعابها وفق طبيعة الموضوع. المعلومة للتوعية العامة؛ وتقييم الحالة الفعلية يعتمد على الوقائع والمستندات والاختصاص القانوني.</p><p>{html.escape(tags)}</p></section>'''

def _related(svc, bid: str, topic: str) -> list[dict[str,str]]:
    """Find only contextually plausible published posts for future-article links."""
    stopwords = {
        "في", "من", "على", "عن", "الى", "إلى", "ما", "هل", "كيف", "متى", "مع",
        "هذا", "هذه", "ذلك", "تلك", "التي", "الذي", "و", "او", "أو", "ثم",
        "قانون", "القانون", "مصر", "المصري", "المصرية", "شرح", "دليل", "كيفية",
    }
    def terms(value: str) -> set[str]:
        text = str(value or "").casefold()
        text = re.sub(r"[إأآٱ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
        return {x for x in re.findall(r"[\u0600-\u06ff\w]+", text)
                if len(x) > 2 and x not in stopwords}

    topic_terms = terms(topic)
    if len(topic_terms) < 2:
        return []
    candidates: dict[str, dict[str, Any]] = {}
    for term in sorted(topic_terms):
        try:
            data = svc.posts().search(
                blogId=bid, q=term, orderBy="PUBLISHED", fetchBodies=False,
            ).execute()
        except Exception as exc:
            print(f"Related-post search unavailable for {term!r}: {exc}")
            continue
        for item in data.get("items", []) or []:
            title = _clean(item.get("title"))
            url = _clean(item.get("url"))
            if not title or not url:
                continue
            overlap = topic_terms & terms(title)
            if len(overlap) < 2:
                continue
            current = candidates.get(url)
            record = {"title": title, "url": url, "overlap": overlap}
            if current is None or len(overlap) > len(current["overlap"]):
                candidates[url] = record
    ranked = sorted(candidates.values(), key=lambda x: (-len(x["overlap"]), x["title"]))
    return [{"title": item["title"], "url": item["url"]} for item in ranked[:3]]


def _paragraph_html(text: str) -> str:
    return "".join(f"<p>{html.escape(part.strip())}</p>" for part in re.split(r"\n\s*\n+", str(text or "").strip()) if part.strip())


def build_article_html(title: str, topic: str, post: str, image_url: str, legal_sources: str, related: list[dict[str,str]], article: dict[str, Any] | None = None) -> str:
    article = article or {}
    meta_description = str(article.get("meta_description", "")).strip()
    lead = str(article.get("lead", "")).strip() or post
    sections = article.get("sections") if isinstance(article.get("sections"), list) else []
    faq = article.get("faq") if isinstance(article.get("faq"), list) else []
    keywords = [str(x).strip() for x in article.get("keywords", []) if str(x).strip()] if isinstance(article.get("keywords"), list) else []
    from search_geo import build_live_page_metadata
    live_metadata = build_live_page_metadata(
        title=title,
        description=meta_description[:160],
        answer=lead,
        topic=topic,
        keywords=keywords,
    )
    meta_description = str(live_metadata["description"])[:160]
    lead = str(live_metadata["answer"])
    keywords = list(live_metadata["keywords"])

    img = ""
    if image_url:
        alt_text = _clean(title)[:140]
        img = f'<figure><img src="{html.escape(image_url, quote=True)}" alt="{html.escape(alt_text, quote=True)}" title="{html.escape(alt_text, quote=True)}" loading="eager" decoding="async" style="width:100%;height:auto;border-radius:12px"></figure>'

    sections_html = "".join(
        f'<section><h2>{html.escape(str(item.get("heading", "")))}</h2>{_paragraph_html(str(item.get("body", "")))}</section>'
        for item in sections if isinstance(item, dict) and str(item.get("heading", "")).strip() and str(item.get("body", "")).strip()
    )
    faq_html = ""
    if faq:
        faq_html = '<section><h2>أسئلة شائعة</h2>' + "".join(
            f'<div><h3>{html.escape(str(item.get("question", "")))}</h3>{_paragraph_html(str(item.get("answer", "")))}</div>'
            for item in faq if isinstance(item, dict) and str(item.get("question", "")).strip() and str(item.get("answer", "")).strip()
        ) + "</section>"

    author_url = f"{DEFAULT_BLOG_URL.rstrip('/')}/p/blog-page_03.html"  # canonical author identity ProfilePage
    byline = (
        f'<p class="article-byline">بقلم '
        f'<span itemprop="author" itemscope itemtype="https://schema.org/Person">'
        f'<a itemprop="url" href="{html.escape(author_url, quote=True)}">'
        f'<span itemprop="name">محمود خيرت رجب</span></a></span>'
        f' — محامٍ ومستشار قانوني للأفراد والشركات · '
        f'<a rel="me" href="{FACEBOOK_URL}">فيسبوك</a> · '
        f'<a rel="me" href="{LINKEDIN_URL}">لينكدإن</a> · '
        f'<a rel="me" href="{YOUTUBE_URL}">يوتيوب الرسمي</a></p>'
    )

    rel = "".join(f'<li><a href="{html.escape(item["url"], quote=True)}">{html.escape(item["title"])}</a></li>' for item in related)
    related_html = f'<section><h2>اقرأ أيضًا</h2><ul>{rel}</ul></section>' if rel else ""
    sources_html = ""
    if legal_sources and _clean(legal_sources):
        source_text = str(legal_sources).strip()
        if "LEGAL RESEARCH PACKET" in source_text:
            # Research instructions and retrieval notes are internal metadata,
            # not article copy. Render only retrieved, explicitly linked sources.
            source_items = []
            for block in re.split(r"(?m)^SOURCE\s+\d+\s*$", source_text):
                url_match = re.search(r"(?m)^URL:\s*(https?://\S+)", block)
                if not url_match:
                    continue
                source_url = url_match.group(1).strip().rstrip(").,;")
                # Only render HTTPS sources that passed legal_research's live retrieval
                # and belong to the Egyptian court/government/approved legal registry.
                from legal_research import _allowed as _allowed_legal_source
                if not _allowed_legal_source(source_url):
                    continue
                title_match = re.search(r"(?m)^Title:\s*(.+)$", block)
                court_match = re.search(r"(?m)^Court/source:\s*(.+)$", block)
                case_match = re.search(r"(?m)^Case number:\s*(.+)$", block)
                date_match = re.search(r"(?m)^Date:\s*(.+)$", block)
                source_title = _clean(title_match.group(1)) if title_match else source_url
                details = []
                if court_match and _clean(court_match.group(1)) not in {"", "N/A"}:
                    details.append(_clean(court_match.group(1)))
                if case_match and _clean(case_match.group(1)) not in {"", "N/A"}:
                    details.append("رقم القضية: " + _clean(case_match.group(1)))
                if date_match and _clean(date_match.group(1)) not in {"", "N/A", "not stated"}:
                    details.append("التاريخ: " + _clean(date_match.group(1)))
                detail_html = f"<small>{html.escape(' — '.join(details))}</small>" if details else ""
                source_items.append(
                    f'<li><a href="{html.escape(source_url, quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(source_title)}</a>{detail_html}</li>'
                )
            if source_items:
                sources_html = '<section><h2>المصادر القانونية</h2><ul>' + "".join(source_items) + "</ul></section>"
        else:
            sources_html = f'<section><h2>المصادر القانونية</h2>{_paragraph_html(source_text)}</section>'
    published_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    image_meta = f'<meta itemprop="image" content="{html.escape(image_url, quote=True)}">' if image_url else ""
    keyword_meta = "".join(
        f'<meta itemprop="keywords" content="{html.escape(keyword, quote=True)}">'
        for keyword in keywords[:12]
    )
    publisher_meta = (
        '<span itemprop="publisher" itemscope itemtype="https://schema.org/Organization">'
        '<meta itemprop="name" content="مدونة اسأل محمود">'
        f'<meta itemprop="url" content="{html.escape(DEFAULT_BLOG_URL, quote=True)}">'
        '</span>'
    )
    provenance_meta = (
        '<meta itemprop="inLanguage" content="ar-EG">'
        f'<meta itemprop="articleSection" content="{html.escape(_clean(topic), quote=True)}">'
        f'<meta itemprop="datePublished" content="{published_at}">'
        f'<meta itemprop="dateModified" content="{published_at}">'
        f'{image_meta}{keyword_meta}{publisher_meta}'
    )
    # Put the answer before author/social links so both readers and crawlers
    # encounter the legal answer immediately after the lead image.
    answer_first = f'<section class="answer-first"><h2>الإجابة المختصرة</h2>{_paragraph_html(lead)}</section>'
    return f'<article class="khyrat-legal-article" itemscope itemtype="https://schema.org/BlogPosting">{provenance_meta}<meta itemprop="headline" content="{html.escape(title, quote=True)}"><meta itemprop="description" content="{html.escape(meta_description or lead[:180], quote=True)}">{img}{answer_first}{byline}{sections_html}{faq_html}{sources_html}{related_html}{_footer(topic)}</article>'

def _fallback_article(topic: str, post: str, legal_sources: str) -> dict[str, Any]:
    """Independent Blogger article; spreadsheet title/angle labels never become article copy."""
    body = _strip_editorial_metadata(_clean(post))
    source_text = _strip_editorial_metadata(_clean(legal_sources))
    sentences = [x.strip() for x in re.split(r"(?<=[؟!])\s+|(?<=[.،])\s+", body) if x.strip()]
    evidence = " ".join(sentences[:5]).strip() or body
    # Do not reuse the Sheet topic/title verbatim. The title is built from the
    # reader's legal question and the underlying content.
    title = "ما الذي يجب مراجعته قبل اتخاذ أي إجراء قانوني؟"
    if "عقد" in body:
        title = "قبل توقيع أي عقد: نقاط قانونية يجب مراجعتها"
    elif "إنذار" in body or "إخطار" in body:
        title = "قبل إرسال أو استلام إنذار قانوني: ما الذي يجب مراجعته؟"
    elif "إيجار" in body:
        title = "مشكلات الإيجار: ما الذي يجب مراجعته قبل اتخاذ إجراء؟"
    elif "عمل" in body or "موظف" in body:
        title = "في مسائل العمل: ما الذي يجب مراجعته قبل اتخاذ القرار؟"
    elif "شيك" in body or "أمانة" in body:
        title = "في الشيكات وإيصالات الأمانة: ما الذي يجب مراجعته قانونيًا؟"
    article = {
        "title": title,
        "meta_description": "شرح قانوني عملي يوضح ما الذي يجب مراجعته في الوقائع والمستندات والإجراءات قبل اتخاذ قرار قانوني",
        "excerpt": "دليل عملي يركز على الوقائع والمستندات والخطوات التي قد تؤثر في التقييم القانوني",
        "lead": f"قبل اتخاذ أي خطوة قانونية، المهم ليس اسم المشكلة وحده، وإنما ما حدث فعليًا وما يثبته من مستندات ومراسلات وإجراءات. {evidence}",
        "sections": [
            {"heading": "متى تبدأ المشكلة القانونية فعليًا؟", "body": evidence},
            {"heading": "ما الوقائع التي تغيّر الموقف القانوني؟", "body": f"راجع التسلسل الزمني للوقائع، وصفة كل طرف، وما تم الاتفاق عليه أو إبلاغه أو تنفيذه. {body}"},
            {"heading": "ما المستندات التي يجب مراجعتها؟", "body": "اجمع العقود والمراسلات والإيصالات والإخطارات وأي مستند يثبت الواقعة، ثم رتبها زمنيًا. دلالة المستند تعتمد على مضمونه وتاريخه وعلاقته المباشرة بالواقعة."},
            {"heading": "ما الأخطاء التي يجب تجنبها؟", "body": "تجنب اتخاذ إجراء قبل مراجعة المستندات، أو الاعتماد على قاعدة عامة دون التأكد من انطباقها، أو تجاهل المواعيد والإخطارات والإجراءات اللازمة."},
            {"heading": "كيف تتعامل مع الموقف قبل اتخاذ القرار؟", "body": f"ابدأ بتثبيت الوقائع، ثم حصر المستندات، ثم تحديد الإجراء المقترح وآثاره المحتملة، وبعد ذلك راجع القواعد القانونية المنطبقة. {('المصادر القانونية المتاحة للمحتوى: ' + source_text) if source_text else ''}"},
        ],
        "faq": [
            {"question": "هل يكفي وصف المشكلة وحده لتحديد الموقف القانوني؟", "answer": "لا، لأن التقييم يعتمد على الوقائع والمستندات والصفة والإجراءات التي تمت بالفعل."},
            {"question": "ما أول شيء يجب مراجعته قبل اتخاذ إجراء؟", "answer": "ابدأ بالوقائع الثابتة والمستندات والتسلسل الزمني وأي إخطارات أو إجراءات سابقة."},
            {"question": "هل القاعدة القانونية العامة تنطبق على كل الحالات المتشابهة؟", "answer": "ليس بالضرورة؛ الفروق في الوقائع والمستندات والصفة القانونية قد تؤثر في النتيجة."},
        ],
        "keywords": ["قانون مصر", "حقوق قانونية", "إجراءات قانونية", "مستندات قانونية"],
    }
    return _article_copy(article)

def _canonical_blog_content(value: str) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<style[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip().casefold()
    return text


def _list_blogger_posts(svc, bid: str) -> list[dict]:
    """Read all Blogger posts without mutating published content."""
    all_items = []
    token = None
    while True:
        kwargs = {"blogId": bid, "maxResults": 500, "fetchBodies": True, "fetchImages": True}
        if token:
            kwargs["pageToken"] = token
        data = svc.posts().list(**kwargs).execute()
        all_items.extend(data.get("items", []) or [])
        token = data.get("nextPageToken")
        if not token:
            return all_items


def cleanup_duplicate_blogger_posts(svc, bid: str) -> int:
    """Audit exact duplicate posts; never delete or alter a live URL automatically."""
    groups = {}
    for item in _list_blogger_posts(svc, bid):
        title = _canonical_blog_content(item.get("title", ""))
        body = _canonical_blog_content(item.get("content", ""))
        if not title and not body:
            continue
        key = hashlib.sha256((title + "\\n" + body).encode("utf-8")).hexdigest()
        groups.setdefault(key, []).append(item)
    duplicate_count = sum(max(0, len(items) - 1) for items in groups.values())
    print(
        "Blogger duplicate audit: "
        f"{duplicate_count} exact duplicate candidate(s); no posts deleted or URLs changed."
    )
    return duplicate_count


def _find_existing_exact_post(svc, bid: str, title: str, content: str) -> dict | None:
    """Reuse an already-live exact article after an uncertain publish/retry."""
    target_title = _canonical_blog_content(title)
    target_body = _canonical_blog_content(content)
    if not target_title or not target_body:
        return None
    for item in _list_blogger_posts(svc, bid):
        if str(item.get("status", "")).upper() != "LIVE":
            continue
        if _canonical_blog_content(item.get("title", "")) != target_title:
            continue
        if _canonical_blog_content(item.get("content", "")) == target_body:
            return item
    return None

def publish_article(*,topic:str,post:str,image_url:str="",image_path:str="",legal_sources:str="",labels:list[str]|None=None,output_dir:str="generated/blogger") -> dict[str,str]:
    svc=service(); bid=blog_id(svc,os.getenv("BLOGGER_URL",DEFAULT_BLOG_URL).strip())
    if image_path:
        image_url = upload_blogger_image(image_path)
        print(f"Blogger image uploaded to native storage: {image_url}")
    title,search_query,candidates=build_search_title(post)
    article = None
    try:
        article = prepare_article(
            api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            model=os.getenv("GEMINI_MODEL", "").strip() or os.getenv("GEMINI_FALLBACK_MODEL", "").strip(),
            topic=topic,
            post=post,
            legal_sources=legal_sources,
        )
        title = _seo_title(str(article.get("title") or title), fallback=title)
        search_query = title
        candidates = list(dict.fromkeys([title, *[str(x).strip() for x in article.get("keywords", []) if str(x).strip()]]))[:12]
    except Exception as exc:
        print(f"Blogger editorial layer unavailable; using structured article fallback: {exc}")
        article = _fallback_article(topic, post, legal_sources)
        title = str(article.get("title") or title).strip()[:110]
        search_query = title
        candidates = list(dict.fromkeys([title, *[str(x).strip() for x in article.get("keywords", []) if str(x).strip()]]))[:12]
    article = _article_copy(article or {})
    title = str(article.get("title") or title).strip()[:110]
    content=build_article_html(title,topic,post,image_url,legal_sources,_related(svc,bid,topic),article=article)
    keyword_labels = [str(x).strip() for x in (article.get("keywords", []) if isinstance(article.get("keywords"), list) else []) if str(x).strip()]
    labs=normalize_blogger_labels([*(labels or []),*keyword_labels,"قانون مصر"])
    body=build_blogger_post_payload(title, content, labs)

    # Blogger insert is not an idempotent API. Before retrying a potentially
    # successful earlier request, reuse the exact already-live article instead
    # of creating a second public URL.
    existing = _find_existing_exact_post(svc, bid, title, content)
    if existing:
        existing_id = _clean(existing.get("id"))
        existing_url = _clean(existing.get("url"))
        if existing_id and existing_url:
            print(f"Blogger idempotency: exact LIVE article already exists; reusing {existing_url}")
            return {
                "blog_id": bid,
                "post_id": existing_id,
                "post_url": existing_url,
                "title": title,
                "search_query": search_query,
                "search_candidates": json.dumps(candidates, ensure_ascii=False),
                "meta_description": str(article.get("meta_description", "")).strip()[:180],
            }

    # Blogger API v3 publishes by default when isDraft is omitted.
    try:
        result = svc.posts().insert(blogId=bid, body=body).execute()
    except Exception as first_error:
        status = getattr(getattr(first_error, "resp", None), "status", None)
        if status != 400 or not labs:
            raise BloggerPublishError(f"Blogger publish failed: {first_error}") from first_error
        print(
            "Blogger rejected the full post payload with HTTP 400; retrying title/content only. "
            f"title_length={len(title)} content_length={len(content)} labels={labs}"
        )
        try:
            result = svc.posts().insert(
                blogId=bid,
                body={"title": title, "content": content},
            ).execute()
        except Exception as fallback_error:
            raise BloggerPublishError(
                f"Blogger rejected both full and title/content-only payloads: {fallback_error}"
            ) from fallback_error
        try:
            svc.posts().patch(
                blogId=bid,
                postId=result["id"],
                body={"labels": labs},
            ).execute()
        except Exception as label_error:
            print(f"WARNING: post published but labels could not be applied: {label_error}")
    pid=_clean(result.get("id")); url=_clean(result.get("url"))
    if not pid or not url: raise BloggerPublishError("Blogger returned incomplete post data.")
    target=Path(output_dir); target.mkdir(parents=True,exist_ok=True); base=_safe_filename(title)
    (target/f"{base}.html").write_text(content,encoding="utf-8")
    (target/f"{base}.txt").write_text(f"{title}\n\n{re.sub(r'<[^>]+>','',content)}\n",encoding="utf-8")
    (target/f"{base}.json").write_text(json.dumps({"title":title,"search_query":search_query,"meta_description":str(article.get("meta_description", "")).strip()[:180],"post_url":url,"post_id":pid,"topic":topic,"image_url":image_url,"labels":labs},ensure_ascii=False,indent=2),encoding="utf-8")
    return {"blog_id":bid,"post_id":pid,"post_url":url,"title":title,"search_query":search_query,"search_candidates":json.dumps(candidates,ensure_ascii=False),"meta_description":str(article.get("meta_description", "")).strip()[:180]}
