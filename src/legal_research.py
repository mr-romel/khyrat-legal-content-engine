from __future__ import annotations
import html as html_lib, re, io, os
from difflib import SequenceMatcher
from datetime import datetime, timezone
import time
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse
import requests

TIMEOUT=8
CURRENT_YEAR=datetime.now(timezone.utc).year
MAX_RESULTS=5
MAX_SOURCE_CHARS=250000
COURT=("cc.gov.eg","www.cc.gov.eg","sccourt.gov.eg","www.sccourt.gov.eg")
ADMIN=("esc.gov.eg","www.esc.gov.eg","stg.esc.gov.eg")
OFFICIAL_GOVERNMENT=("aca.gov.eg","www.aca.gov.eg","sis.gov.eg","www.sis.gov.eg","serv.aswan.gov.eg","mhuc.gov.eg","www.mhuc.gov.eg","urbanharmony.org","www.urbanharmony.org","gothi.gov.eg","www.gothi.gov.eg","caoa.gov.eg","www.caoa.gov.eg","escc.gov.eg","www.escc.gov.eg","cbe.org.eg","www.cbe.org.eg")
OFFICIAL_LAWS=("fra.gov.eg","mof.gov.eg","elpai.idsc.gov.eg","gafi.gov.eg","eta.gov.eg","nosi.gov.eg","moi.gov.eg","cabinet.gov.eg","presidency.eg","moj.gov.eg","labour.gov.eg","parliament.gov.eg","mfa.gov.eg","mohp.gov.eg","moa.gov.eg","customs.gov.eg","esa.gov.eg","mcit.gov.eg","mti.gov.eg","moss.gov.eg","mohesr.gov.eg","moe.gov.eg","mld.gov.eg","mped.gov.eg","cairo.gov.eg","mwri.gov.eg","drc.gov.eg","alamiria.com","www.alamiria.com")
SECONDARY_LAWS=("manshurat.org","www.manshurat.org","lawhub.info","www.lawhub.info")
PUBLIC_SOCIAL=("facebook.com","fb.watch","instagram.com","linkedin.com","x.com","twitter.com","youtube.com","youtu.be","t.me","telegram.me")
LAWS=tuple(set(OFFICIAL_LAWS+SECONDARY_LAWS))

class _P(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag.lower() in {"script","style","noscript","svg"}: self.skip+=1
    def handle_endtag(self,tag):
        if tag.lower() in {"script","style","noscript","svg"} and self.skip: self.skip-=1
    def handle_data(self,data):
        if not self.skip and data.strip(): self.parts.append(data.strip())

class _SearchResults(HTMLParser):
    """Parse DuckDuckGo result anchors independent of HTML attribute order."""
    def __init__(self):
        super().__init__()
        self.items = []
        self._active = None

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return
        attrs = dict(attrs)
        classes = str(attrs.get("class", "")).split()
        href = attrs.get("href", "")
        if "result__a" in classes and href:
            self._active = {"url": _unwrap(html_lib.unescape(href)), "title_parts": []}

    def handle_data(self, data):
        if self._active is not None and data.strip():
            self._active["title_parts"].append(data.strip())

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._active is not None:
            url = str(self._active.get("url", "")).strip()
            title = _clean(" ".join(self._active["title_parts"]))
            if url.startswith("http") and title:
                self.items.append({"url": url, "title": title})
            self._active = None


class _BingResults(HTMLParser):
    """Extract organic links from Bing result containers without depending on attribute order."""
    def __init__(self):
        super().__init__()
        self.items = []
        self._in_result = False
        self._active = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = str(attrs.get("class", "")).split()
        if tag.lower() in {"li", "div"} and "b_algo" in classes:
            self._in_result = True
        if self._in_result and tag.lower() == "a" and attrs.get("href") and self._active is None:
            href = html_lib.unescape(str(attrs["href"]))
            if href.startswith("http"):
                self._active = {"url": href, "title_parts": []}

    def handle_data(self, data):
        if self._active is not None and data.strip():
            self._active["title_parts"].append(data.strip())

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._active is not None:
            title = _clean(" ".join(self._active["title_parts"]))
            if title:
                self.items.append({"url": self._active["url"], "title": title})
            self._active = None
        elif tag.lower() in {"li", "div"} and self._in_result:
            self._in_result = False

def _clean(x): return re.sub(r"\s+"," ",str(x or "")).strip()
def _domain(u):
    return (urlparse(str(u or "")).hostname or "").lower().rstrip(".").removeprefix("www.")


def _host_matches(host, roots):
    host = str(host or "").lower().rstrip(".").removeprefix("www.")
    return any(host == root or host.endswith("." + root) for root in roots)
def _unwrap(u):
    """Resolve search-engine redirect wrappers into their actual destination URL."""
    raw = html_lib.unescape(str(u or "")).strip()
    parsed = urlparse(raw)
    params = parse_qs(parsed.query)
    for key in ("uddg", "url", "u"):
        value = params.get(key, [""])[0]
        if not value:
            continue
        value = unquote(value)
        if value.startswith(("https://", "http://")):
            return value
        # Bing /ck/a links commonly encode the target as base64url after an 'a1' prefix.
        if key == "u" and value.startswith("a1"):
            try:
                import base64
                token = value[2:]
                token += "=" * (-len(token) % 4)
                decoded = base64.urlsafe_b64decode(token).decode("utf-8", "ignore")
                if decoded.startswith(("https://", "http://")):
                    return decoded
            except Exception:
                pass
    return raw

def _trusted_get(url, **kwargs):
    """Retry TLS validation with the OS trust store when certifi lacks a CA.

    Certificate verification is always enabled. This is a compatibility fallback
    for government endpoints whose certificate chain is trusted by the OS store
    but not by the Python certifi bundle.
    """
    try:
        return requests.get(url, **kwargs)
    except requests.exceptions.SSLError as initial_error:
        candidates = []
        configured = os.getenv("SSL_CERT_FILE", "").strip()
        if configured and os.path.isfile(configured):
            candidates.append(configured)
        system_bundle = "/etc/ssl/certs/ca-certificates.crt"
        if os.path.isfile(system_bundle) and system_bundle not in candidates:
            candidates.append(system_bundle)
        for ca_bundle in candidates:
            try:
                return requests.get(url, verify=ca_bundle, **kwargs)
            except requests.exceptions.SSLError:
                continue
        raise initial_error


def _dedupe_search_items(items):
    out, seen = [], set()
    for item in items:
        url = _unwrap(str(item.get("url", "")).strip())
        title = _clean(item.get("title", ""))
        if not url.startswith("https://") or not title or url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "title": title})
        if len(out) >= MAX_RESULTS:
            break
    return out


def _search(q):
    """Use DuckDuckGo first, then an independent Bing HTML result parser on empty/error responses."""
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"}
    ddg_items = []
    try:
        response = _trusted_get(
            "https://html.duckduckgo.com/html/",
            params={"q": q, "kl": "eg-ar"}, headers=headers, timeout=TIMEOUT,
        )
        response.raise_for_status()
        parser = _SearchResults()
        parser.feed(response.text)
        ddg_items = parser.items
    except Exception as exc:
        print(f"Legal research DuckDuckGo unavailable: {q!r} :: {exc}")

    results = _dedupe_search_items(ddg_items)
    if results:
        return results

    try:
        response = _trusted_get(
            "https://www.bing.com/search",
            params={"q": q, "cc": "EG", "setlang": "ar"},
            headers=headers, timeout=TIMEOUT,
        )
        response.raise_for_status()
        parser = _BingResults()
        parser.feed(response.text)
        results = _dedupe_search_items(parser.items)
        if results:
            print(f"Legal research fallback search recovered {len(results)} results via Bing.")
            return results
        print(f"Legal research fallback search returned no parseable organic results: {q!r}")
    except Exception as exc:
        print(f"Legal research Bing fallback unavailable: {q!r} :: {exc}")
    return results

def _ocr_pdf_arabic(pdf_bytes: bytes, source_url: str = "") -> str:
    """OCR scanned official PDFs when embedded text has no Arabic glyphs."""
    import pymupdf
    import pytesseract
    from PIL import Image

    parts = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        # The relevant provisions are generally in the early pages; bound OCR cost.
        for page in list(document)[:30]:
            pix = page.get_pixmap(dpi=170, colorspace=pymupdf.csRGB, alpha=False)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            parts.append(pytesseract.image_to_string(image, lang="ara+eng", config="--psm 6"))
    extracted = _clean(" ".join(parts))
    arabic_chars = sum("\u0600" <= char <= "\u06FF" for char in extracted)
    print(
        f"Legal PDF OCR completed: chars={len(extracted)}; "
        f"arabic_chars={arabic_chars}; pages={len(parts)}; url={source_url}"
    )
    return extracted if arabic_chars >= 30 else ""


def _extract_pdf_text(pdf_bytes: bytes, source_url: str = "") -> str:
    """Extract PDF text using pypdf and PyMuPDF; prefer Arabic-readable output."""
    candidates = []
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        plain_parts = []
        layout_parts = []
        for page in reader.pages:
            try:
                plain_parts.append(page.extract_text() or "")
            except Exception:
                plain_parts.append("")
            try:
                layout_parts.append(page.extract_text(extraction_mode="layout") or "")
            except Exception:
                layout_parts.append("")
        candidates.append(("pypdf", _clean(" ".join(plain_parts))))
        candidates.append(("pypdf-layout", _clean(" ".join(layout_parts))))
    except Exception as exc:
        print(f"Legal PDF pypdf extraction unavailable: {source_url} :: {exc}")

    try:
        import pymupdf
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            fitz_parts = []
            for page in document:
                try:
                    fitz_parts.append(page.get_text("text"))
                except Exception:
                    fitz_parts.append("")
        candidates.append(("pymupdf", _clean(" ".join(fitz_parts))))
    except Exception as exc:
        print(f"Legal PDF PyMuPDF extraction unavailable: {source_url} :: {exc}")

    if not candidates:
        return ""
    engine, extracted = max(
        candidates,
        key=lambda item: (
            sum("\u0600" <= char <= "\u06FF" for char in item[1]),
            len(item[1]),
        ),
    )
    arabic_chars = sum("\u0600" <= char <= "\u06FF" for char in extracted)
    if arabic_chars < 30:
        try:
            ocr_text = _ocr_pdf_arabic(pdf_bytes, source_url)
            ocr_chars = sum("\u0600" <= char <= "\u06FF" for char in ocr_text)
            if ocr_chars > arabic_chars:
                engine, extracted, arabic_chars = "tesseract-ara", ocr_text, ocr_chars
        except Exception as exc:
            print(f"Legal PDF OCR unavailable: {source_url} :: {exc}")
    print(
        f"Legal PDF extraction completed: engine={engine}; chars={len(extracted)}; "
        f"arabic_chars={arabic_chars}; url={source_url}"
    )
    return extracted[:MAX_SOURCE_CHARS] if arabic_chars >= 30 else ""



def _fetch(u):
    """Fetch source text with bounded retries for transient transport/server failures only."""
    response = None
    for attempt in range(2):
        try:
            response = _trusted_get(
                u,
                headers={"User-Agent": "Mozilla/5.0 Khyrat-Legal-Content-Engine/1.0"},
                timeout=TIMEOUT,
            )
            if response.status_code in {429, 500, 502, 503, 504} and attempt == 0:
                print(f"Legal source transient HTTP {response.status_code}; retrying once: {u}")
                time.sleep(0.5)
                continue
            response.raise_for_status()
            break
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            if attempt == 0:
                print(f"Legal source transient transport error; retrying once: {u} :: {exc}")
                time.sleep(0.5)
                continue
            print(f"Legal research source unavailable after retry: {u} :: {exc}")
            return ""
        except Exception as exc:
            print(f"Legal research source unavailable: {u} :: {exc}")
            return ""
    if response is None:
        return ""
    content_type = response.headers.get("content-type", "").lower()
    if "pdf" in content_type or urlparse(u).path.lower().endswith(".pdf"):
        return _extract_pdf_text(response.content, u)
    try:
        parser = _P()
        parser.feed(response.text)
        return _clean(" ".join(parser.parts))[:MAX_SOURCE_CHARS]
    except Exception as parse_exc:
        print(f"Legal source HTML parsing failed: {u} :: {parse_exc}")
        return ""

def _case(t):
    for pat in [
        r"(?:الطعن|الطعن رقم)\s*(?:رقم\s*)?([٠-٩0-9]+\s+لسنة\s+[٠-٩0-9]+\s+ق(?:ضائية)?)",
        r"(?:الطعن|الطعن رقم)\s+رقم\s*([٠-٩0-9]+\s+لسنة\s+[٠-٩0-9]+\s+ق(?:ضائية)?)"]:
        m=re.search(pat,t,re.I)
        if m:return _clean(m.group(1))
    return ""
def _date(t):
    m=re.search(r"(?:جلسة|بتاريخ|تاريخ الجلسة)\s*([٠-٩0-9]{1,2}[./-][٠-٩0-9]{1,2}[./-][٠-٩0-9]{2,4})",t)
    return m.group(1) if m else ""
def _effective(t):
    patterns = [
        r"(?:يعمل به|تاريخ العمل به|بدء العمل به)\s*(?:من|اعتبارًا من|اعتبارا من)?\s*([^،.;]{4,80})",
        r"(?:صدر|صدرت)\s+[^.]{0,80}\s+(?:في|بتاريخ)\s*([٠-٩0-9]{1,2}[./-][٠-٩0-9]{1,2}[./-][٠-٩0-9]{2,4})",
    ]
    for pattern in patterns:
        m=re.search(pattern,t,re.I)
        if m:
            return _clean(m.group(1))
    return ""


def _research_topic_terms(topic: str) -> list[str]:
    """Extract topic terms generically; editorial angle suffixes are not legal subjects."""
    value = re.sub(
        r"(?i)(?:\s*[—–|:;,-]\s*)?(?:زاوية\s*(?:جديدة|أخرى|اخري|اخرى|مختلفة)|"
        r"check\s*[-_ ]?\s*list|checklist|content\s*angle|editorial\s*angle|"
        r"hook\s*pattern|خطة\s*المحتوى).*$",
        "",
        str(topic or ""),
    )
    normalized = _norm_legal_text(value)
    stop = {
        "قانون", "القانون", "مصر", "المصري", "المصرية", "بشأن", "بخصوص",
        "موضوع", "حالة", "حالات", "شرح", "معلومة", "علامات", "تحذيرية",
        "قبل", "بعد", "اتخاذ", "عملي", "عملية", "قائمة", "فحص",
        "checklist", "جديدة", "زاوية", "مختلفة", "عن", "في", "من", "على",
        "الى", "إلى", "و", "او", "أو", "مع", "هل", "كيف", "متى",
        "الاداره", "الادارة", "اداره", "القرار", "قرار", "اداري", "الاداري",
        "العامه", "العامة", "عامه",
    }
    terms = []
    for token in re.findall(r"[\u0621-\u064A]{3,}", normalized):
        if token not in stop and token not in terms:
            terms.append(token)
    return terms[:8]



def _topic_evidence_terms(topic: str) -> list[str]:
    """Expand editorial topic wording into legally equivalent source terminology."""
    normalized = _norm_legal_text(topic)
    terms = list(_research_topic_terms(topic))
    aliases = []
    if "انتحال" in normalized or "الشخصيه" in normalized:
        aliases.extend([
            "انتحال صفة", "صفة كاذبة", "صفة غير صحيحة", "انتحال صفة موظف عام",
            "اسم كاذب", "تداخل في وظيفة عمومية", "صفة رسمية من الحكومة",
            "اختلاس الألقاب والوظائف", "الاتصاف بها بدون حق",
        ])
    if any(term in normalized for term in ("الحياة الخاصة", "انتهاك حرمة", "خصوصية")):
        aliases.extend([
            "انتهاك حرمة الحياة الخاصة", "الاعتداء على حرمة الحياة الخاصة",
            "خصوصية أي شخص دون رضاه", "نشر معلومات أو صور تنتهك الخصوصية",
            "تسجيل أو نقل محادثات في مكان خاص", "التقاط صورة شخص في مكان خاص",
            "قانون مكافحة جرائم تقنية المعلومات", "المادة 25",
            "المادة 309 مكرر", "قانون العقوبات",
        ])
    if "امتناع" in normalized and "الادارة" in normalized:
        aliases.extend([
            "امتناع الإدارة", "رفض السلطات الإدارية", "القرارات الإدارية",
            "قرار إداري سلبي", "اتخاذ قرار",
        ])
    if "تفتيش" in normalized and any(term in normalized for term in ("هاتف", "موبايل", "محمول")):
        aliases.extend([
            "تفتيش الهاتف المحمول", "تفتيش الهواتف المحمولة",
            "ضبط الهاتف المحمول", "ضبط الهواتف المحمولة",
            "فحص الهاتف المحمول", "فحص الأجهزة الإلكترونية",
            "تفتيش الأجهزة الإلكترونية", "ضبط الأجهزة الرقمية",
            "الأجهزة المحمولة", "البيانات الرقمية", "المراسلات الإلكترونية",
        ])
    if any(term in normalized for term in ("وظيفه", "الوظيفه", "وظيفة", "الوظيفة", "تعيين", "الخدمه المدنيه", "الخدمة المدنية")):
        aliases.extend([
            "الوظائف المدنية حق للمواطنين", "الكفاءة والجدارة",
            "التعيين بموجب قرار", "شغل الوظائف", "الوظائف الشاغرة والممولة",
            "امتحان ينفذه الجهاز", "لجنة للاختيار", "شروط شغل الوظائف",
            "الخدمة المدنية", "الوظائف العامة", "الوظائف المدنية", "الوظيفة المدنية",
            "التعيين في الوظائف", "قانون الخدمة المدنية",
            "قانون الخدمة المدنية رقم 81 لسنة 2016", "وظائف شاغرة وممولة",
            "لجنة الاختيار", "امتحان التعيين", "المادة 12",
        ])
    for alias in aliases:
        for token in re.findall(r"[\u0621-\u064A]{3,}", _norm_legal_text(alias)):
            if token not in terms:
                terms.append(token)
    if any(term in normalized for term in ("وظيفه", "الوظيفه", "تعيين", "الخدمه المدنيه")):
        for token in ("الوظائف", "المدنية", "الكفاءة", "الجدارة", "التعيين", "شاغرة", "ممولة", "الامتحان"):
            if token not in terms:
                terms.append(token)
    return terms

def _matching_source_words(terms: list[str], text: str) -> list[tuple[str, int]]:
    """Match exact words and close Arabic inflections without a per-topic synonym table."""
    words = [(match.group(0), match.start()) for match in re.finditer(r"[\u0621-\u064A]{3,}", text)]
    matched = []
    for term in terms:
        candidates = [
            (word, position) for word, position in words
            if word == term or (min(len(word), len(term)) >= 5 and SequenceMatcher(None, term, word).ratio() >= 0.62)
        ]
        if candidates:
            matched.extend(candidates[:4])
    return matched


def _topic_match_satisfied(topic: str, searchable: str) -> bool:
    """Require positive evidence for both the search act and device concept.

    Explicitly negated mentions (for example, "دون أي إشارة إلى التفتيش")
    are not evidence that a source discusses the legal issue.
    """
    normalized_topic = _norm_legal_text(topic)
    if "تفتيش" in normalized_topic and any(
        term in normalized_topic for term in ("هاتف", "موبايل", "محمول")
    ):
        positive_text = _norm_legal_text(searchable)
        negative_patterns = (
            r"(?:دون|بدون)\s+(?:اي\s+)?اشار(?:ه|ة)\s+الي\s+[^،؛.!؟]{0,180}",
            r"(?:لا|لم)\s+(?:يتناول|يشير|يتطرق|يتضمن|يذكر)\s+[^،؛.!؟]{0,180}",
            r"لا\s+(?:توجد|يوجد)\s+(?:اي\s+)?اشار(?:ه|ة)\s+الي\s+[^،؛.!؟]{0,180}",
            r"ليس\s+به\s+(?:اي\s+)?ذكر\s+لـ?[^،؛.!؟]{0,180}",
        )
        for pattern in negative_patterns:
            positive_text = re.sub(pattern, " ", positive_text)
        # Explicitly negative references must not count as positive legal coverage.
        # Keep this second, compact guard after normalization to cover punctuation
        # and OCR variants in government pages.
        explicit_negative = re.compile(
            r"(?:دون|بدون)\s+(?:اي\s+)?اشار(?:ه|ة)\s+الي\s+(?:التفتيش|الضبط|الفحص)"
        )
        positive_text = explicit_negative.sub(" ", positive_text)
        act_terms = ["تفتيش", "ضبط", "فحص"]
        device_terms = ["هاتف", "محمول", "موبايل", "جهاز", "الكتروني", "رقمي", "بيانات"]
        return bool(
            _matching_source_words(act_terms, positive_text)
            and _matching_source_words(device_terms, positive_text)
        )
    core_terms = _research_topic_terms(topic)
    matched = [term for term in core_terms if _matching_source_words([term], searchable)]
    evidence_terms = _topic_evidence_terms(topic)
    generic_aliases = {
        "الاداره", "الادارة", "اداره", "القرار", "قرار", "اداري", "الاداري",
        "الاداريه", "الادارية", "ادارية", "العامه", "العامة", "حق", "على", "المواطنين",
        "للمواطنين", "قانون", "القانون",
    }
    alias_terms = [
        term for term in evidence_terms
        if term not in core_terms and term not in generic_aliases
    ]
    alias_matches = [term for term in alias_terms if _matching_source_words([term], searchable)]
    # Some official Egyptian sources use the statutory synonym rather than the
    # editorial wording (e.g. "الوظائف المدنية" instead of "الوظيفة العامة").
    # Accept two distinct topic-specific aliases, but never generic title words.
    return bool(core_terms) and (
        len(set(matched)) >= min(2, len(core_terms))
        or (bool(matched) and bool(alias_matches))
        or len(set(alias_matches)) >= 2
    )


def _source_evidence(text: str, topic: str) -> str:
    """Extract topic-matched passages from any Egyptian legal subject, not a topic whitelist."""
    value = _norm_legal_text(text)
    terms = _topic_evidence_terms(topic)
    if not value or not terms:
        return ""
    # Explicitly negated mentions are not topic evidence.
    if not _topic_match_satisfied(topic, value):
        return ""
    core_terms = _research_topic_terms(topic)
    core_matches = sum(1 for term in core_terms if _matching_source_words([term], value))
    generic_aliases = {
        "الاداره", "الادارة", "اداره", "القرار", "قرار", "اداري", "الاداري",
        "الاداريه", "الادارية", "ادارية", "العامه", "العامة", "حق", "على", "المواطنين",
        "للمواطنين", "قانون", "القانون",
    }
    alias_terms = [
        term for term in terms
        if term not in core_terms and term not in generic_aliases
    ]
    alias_matches = sum(1 for term in alias_terms if _matching_source_words([term], value))
    # Generic words such as "قرار" or "إدارة" cannot make an unrelated
    # government page look topic-relevant. Require two core matches, or one
    # core match plus a distinct legal synonym/alias.
    if not (
        core_matches >= 2
        or (core_matches >= 1 and alias_matches >= 1)
        or alias_matches >= 2
    ):
        return ""

    windows = []
    for matched_word, position in _matching_source_words(terms, value):
        start = max(0, position - 900)
        prefix = value[start:position]
        # If an article heading is nearby, start there rather than copying a long,
        # irrelevant introduction before the matching statutory passage.
        article_markers = list(re.finditer(r"(?:المادة|مادة)\s*(?:\(?\s*[٠-٩0-9]+\s*\)?)?", prefix))
        following = value[position:min(len(value), position + 320)]
        article_after = re.search(r"(?:المادة|مادة)\s*(?:\(?\s*[٠-٩0-9]+\s*\)?)?", following)
        if article_after:
            start = position + article_after.start()
        elif article_markers:
            start += article_markers[-1].start()
        else:
            start = max(0, position - 80)
        end = min(len(value), max(position + 900, start + 900))
        snippet = value[start:end].strip()
        if snippet and all(abs(start - old_start) > 240 for old_start, _ in windows):
            windows.append((start, snippet))
        if len(windows) >= 8:
            break
    if not windows:
        return ""
    # Preserve exact statutory identifiers from the successfully fetched source body.
    # Topic excerpts are intentionally short, but citation validation must also see
    # article/law references elsewhere in that same retrieved document.
    law_refs = []
    law_pattern = r"(?:قانون|القانون)[^،؛.]{0,80}?(?:رقم\s*)?([٠-٩0-9]+)\s+لسنة\s+([٠-٩0-9]+)"
    for match in re.finditer(law_pattern, value, re.I):
        reference = f"قانون رقم {match.group(1)} لسنة {match.group(2)}"
        if reference not in law_refs:
            law_refs.append(reference)

    article_refs = []
    article_pattern = r"(?:المادة|مادة)\s*[（(]?\s*([٠-٩0-9]+)\s*[）)]?"
    # Article numbers are admitted only when they occur in a topic-matched excerpt,
    # not merely somewhere in an unrelated part of a large statute.
    for _, snippet in windows:
        for match in re.finditer(article_pattern, snippet, re.I):
            reference = f"المادة {match.group(1)}"
            if reference not in article_refs:
                article_refs.append(reference)

    excerpts = [snippet for _, snippet in sorted(windows)]
    return _clean(" ".join(law_refs + article_refs + excerpts))[:9000]

def _quote(t,topic,max_words=24):
    terms=[x for x in re.findall(r"[\u0600-\u06ff]{4,}",topic) if x not in {"قانون","مصر","الموضوع"}]
    # Short, complete sentences can still be meaningful source quotations.
    ss=[s.strip() for s in re.split(r"(?<=[.!؟])\s+",t) if 5<=len(s.split())<=80]
    if not ss:return ""
    ss.sort(key=lambda s:sum(term in s for term in terms),reverse=True)
    return _clean(" ".join(ss[0].split()[:max_words]))
def _allowed(u):
    parsed = urlparse(str(u or ""))
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    trusted_roots = {
        str(root).lower().removeprefix("www.").rstrip(".")
        for root in (*COURT, *ADMIN, *OFFICIAL_GOVERNMENT, *OFFICIAL_LAWS, *SECONDARY_LAWS)
    }
    return parsed.scheme.lower() == "https" and bool(host) and any(
        host == root or host.endswith("." + root)
        for root in trusted_roots
    )



def _foreign_jurisdiction_signal(url: str, title: str, body: str) -> str:
    """Detect non-Egyptian Moroccan legal material before it enters an Egyptian research packet."""
    host = (urlparse(str(url or "")).hostname or "").lower().rstrip(".")
    if host == "ma" or host.endswith(".ma"):
        return "moroccan_country_domain"
    normalized = _norm_legal_text(" ".join((title, body)))
    markers = (
        "المملكه المغربيه", "القانون المغربي", "القانون الجنائي المغربي",
        "مدونه الاسره", "مدونه الشغل", "الظهير الشريف",
        "محكمه النقض المغربيه", "المحكمه الاداريه المغربيه", "المغرب",
    )
    for marker in markers:
        if _norm_legal_text(marker) in normalized:
            return "foreign_moroccan_legal_reference:" + marker
    return ""


def _public_url_allowed(url: str) -> bool:
    """Allow public HTTPS context without treating it as legal authority."""
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").lower().rstrip(".").removeprefix("www.")
    if parsed.scheme.lower() != "https" or not host or parsed.username or parsed.password:
        return False
    if host in {"localhost", "127.0.0.1", "::1"} or "." not in host:
        return False
    if host in {"google.com", "bing.com", "duckduckgo.com", "search.yahoo.com"}:
        return False
    return True


def _norm_legal_text(value: str):
    value = str(value or "").casefold()
    value = re.sub(r"[إأآٱ]", "ا", value).replace("ى", "ي")
    # Definite-article form used in official statute headings is equivalent
    # to the common citation form used in social copy.
    value = value.replace("القانون رقم", "قانون رقم")
    value = re.sub(r"[٠-٩]", lambda m: str("٠١٢٣٤٥٦٧٨٩".index(m.group(0))), value)
    value = re.sub(r"[\u064B-\u065F\u0670ـ]", "", value)
    return re.sub(r"\s+", " ", value).strip()


def extract_precise_legal_claims(text: str) -> list[str]:
    """Return precise legal references that must be supported by retrieved source text."""
    value = str(text or "")
    claims: list[str] = []
    patterns = [
        r"قانون\s+(?:رقم\s*)?[٠-٩0-9]+\s+لسنة\s+[٠-٩0-9]+",
        r"المادة\s*(?:رقم\s*)?[（(]?\s*(?:[٠-٩0-9]+|الأولى|الاولى|الثانية|الثانيه|الثالثة|الثالثه|الرابعة|الرابعه|الخامسة|الخامسه|السادسة|السادسه|السابعة|السابعه|الثامنة|الثامنه|التاسعة|التاسعه|العاشرة|العاشره)\s*[）)]?(?:\s+من\s+قانون\s+(?:رقم\s*)?[٠-٩0-9]+\s+لسنة\s+[٠-٩0-9]+)?",
        r"(?:الطعن|الطعن رقم)\s*(?:رقم\s*)?[٠-٩0-9]+\s+لسنة\s+[٠-٩0-9]+\s+ق(?:ضائية)?",
        r"جلسة\s*[٠-٩0-9]{1,2}[./-][٠-٩0-9]{1,2}[./-][٠-٩0-9]{2,4}",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, value, flags=re.I):
            claim = _clean(match.group(0))
            if claim and claim not in claims:
                claims.append(claim)
    return claims


def validate_legal_citations(text: str, research_packet: str) -> list[str]:
    """Block unsupported or fabricated precise citations before social publication."""
    value = str(text or "")
    normalized_post = _norm_legal_text(value)
    # Spreadsheet/user-supplied notes are leads, not verification evidence.
    verified_packet = str(research_packet or "").split("EXISTING SHEET LEGAL SOURCES:", 1)[0]
    source_blocks = re.split(r"(?m)^SOURCE\s+\d+\s*$", verified_packet)
    eligible_evidence = [source_blocks[0]]
    for block in source_blocks[1:]:
        source_type = re.search(r"(?m)^Type:\s*(\S+)", block)
        # Only explicitly typed primary/official source blocks can verify
        # precise legal citations. Secondary, missing-type, and unknown blocks
        # remain context only and cannot satisfy this evidentiary requirement.
        if not source_type or source_type.group(1) not in {
            "current_legislation_source", "judgment_or_principle", "official_government_source"
        }:
            continue
        eligible_evidence.append(block)
    normalized_evidence = _norm_legal_text("\n".join(eligible_evidence))

    issues: list[str] = []
    if "قانون الادارة العامة" in normalized_post:
        issues.append("اسم تشريع غير موثق/مريب: قانون الإدارة العامة؛ احذف الإسناد أو استبدله بنص مصري محدد تم التحقق منه.")

    for claim in extract_precise_legal_claims(value):
        if _norm_legal_text(claim) not in normalized_evidence:
            issues.append(f"إحالة قانونية دقيقة لم تظهر حرفيًا في أدلة المصادر المسترجعة: {claim}")
    return list(dict.fromkeys(issues))



def has_verified_legal_source(packet: str) -> bool:
    """Require a retrieved, whitelisted primary/official source block.

    Secondary legal databases remain useful research leads, but they cannot
    independently satisfy the publication source gate.
    """
    text = str(packet or "").split("EXISTING SHEET LEGAL SOURCES:", 1)[0]
    blocks = re.split(r"(?m)^SOURCE\s+\d+\s*$", text)
    allowed_types = {"current_legislation_source", "judgment_or_principle", "official_government_source"}
    for block in blocks[1:]:
        match = re.search(r"(?m)^URL:\s*(https://\S+)", block)
        source_type = re.search(r"(?m)^Type:\s*(\S+)", block)
        evidence = re.search(r"(?ms)^VERIFIED SOURCE TEXT \(retrieved\):\s*(.+)$", block)
        evidence_text = " ".join(evidence.group(1).split()) if evidence else ""
        title = re.search(r"(?m)^Title:\s*\S", block)
        topic_match = re.search(r"(?m)^Topic:\s*(.+)$", text)
        topic = topic_match.group(1).strip() if topic_match else ""
        topic_relevant = not topic or bool(_source_evidence(evidence_text, topic))
        if (
            match and source_type and source_type.group(1) in allowed_types
            and len(evidence_text) >= 30 and title
            and _allowed(match.group(1).rstrip(").,;"))
            and topic_relevant
        ):
            return True
    return False


def research_legal_topic(topic, existing=""):
    """Discover and verify Egyptian legal sources for any topic through generic topic-first search."""
    raw_topic = _clean(topic)
    if not raw_topic:
        return _clean(existing)
    topic = re.sub(
        r"(?i)(?:\s*[—–|:;,-]\s*)?(?:زاوية\s*(?:جديدة|أخرى|اخري|اخرى|مختلفة)|"
        r"check\s*[-_ ]?\s*list|checklist|content\s*angle|editorial\s*angle|"
        r"hook\s*pattern|خطة\s*المحتوى).*$",
        "",
        raw_topic,
    ).strip()
    terms = _topic_evidence_terms(topic)
    if not terms:
        return (
            "LEGAL RESEARCH PACKET — VERIFIED WEB SOURCES ONLY\n"
            f"Research date: {datetime.now(timezone.utc).date().isoformat()}\n"
            f"Topic: {topic}\n"
            "No sufficiently specific legal search terms could be extracted automatically."
        )

    # Topic-first discovery across Egyptian courts, official government domains,
    # the Egyptian legislation portal and a secondary legal database.
    queries = [
        f'"{topic}" مصر قانون تشريع',
        f'"{topic}" نص قانوني مصر',
        f'site:cc.gov.eg "{topic}"',
        f'site:sccourt.gov.eg "{topic}" حكم OR مبدأ',
        f'site:esc.gov.eg "{topic}" حكم المحكمة الإدارية العليا',
        f'site:aca.gov.eg "{topic}"',
        f'site:gov.eg "{topic}" قانون OR قرار OR لائحة',
        f'site:elpai.idsc.gov.eg "{topic}" تشريع',
        f'site:alamiria.com "{topic}" قرار وزارة OR الوقائع المصرية',
        f'site:moj.gov.eg "{topic}" قانون',
        f'site:manshurat.org "{topic}" قانون مصر',
        f'"{topic}" شرح قانوني مصر',
        f'"{topic}" فيسبوك مصر',
        f'site:facebook.com "{topic}"',
        f'site:linkedin.com "{topic}"',
        f'site:youtube.com "{topic}"',
        f'site:instagram.com "{topic}"',
        f'site:x.com "{topic}" OR site:twitter.com "{topic}"',
        f'site:t.me "{topic}" OR site:telegram.me "{topic}"',
        f'site:reddit.com "{topic}" مصر',
        f'"{topic}" محامي شرح تجربة عملية',
        f'"{topic}" بحث قانوني مجلة جامعة مصر',
        f'"{topic}" نقابة المحامين OR جمعية قانونية',
        f'"{topic}" صحيفة OR جريدة مصر',
        f'"{topic}" منتدى نقاش سؤال وجواب',
    ]

    # Universal semantic reformulations: derive additional searches from the
    # actual topic terms instead of relying on a hand-maintained topic whitelist.
    # This runs for every legal subject, including newly added queue topics.
    generic_terms = [term for term in terms if len(term) >= 3][:5]
    if generic_terms:
        compact_topic = " ".join(generic_terms[:3])
        queries.extend([
            f'"{compact_topic}" قانون مصري',
            f'"{compact_topic}" مادة تشريع مصر',
            f'"{compact_topic}" حكم قضائي مبدأ',
            f'"{compact_topic}" قرار إداري لائحة',
            f'site:gov.eg "{compact_topic}"',
            f'site:*.gov.eg "{compact_topic}" قانون OR قرار',
        ])

    # Small semantic query expansions for the two current queue subjects. These
    # are discovery terms only; a source still must pass live retrieval and topic evidence.
    normalized_topic = _norm_legal_text(topic)
    if any(term in normalized_topic for term in ("الحياة الخاصة", "انتهاك حرمة", "خصوصية")):
        queries.extend([
            'site:escc.gov.eg/assets/docs/law-175-2018.pdf "حرمة الحياة الخاصة"',
            'site:register.cc.gov.eg "انتهاك حرمة الحياة الخاصة"',
            'site:register.cc.gov.eg "المادة 25" "القانون 175"',
            'site:fra.gov.eg "حرمة الحياة الخاصة" "قانون 175 لسنة 2018"',
            'site:cc.gov.eg "309 مكرر" "حرمة الحياة الخاصة"',
            '"انتهاك حرمة الحياة الخاصة" "القانون رقم 175 لسنة 2018" مصر',
        ])
    if "انتحال" in normalized_topic:
        queries.extend([
            'site:aca.gov.eg "انتحال صفة" موظف عام',
            'site:cc.gov.eg "انتحال صفة كاذبة"',
            'site:sccourt.gov.eg "انتحال صفة" قانون العقوبات',
        ])
    if any(term in normalized_topic for term in ("وظيفه", "الوظيفه", "تعيين", "الخدمه المدنيه")):
        queries.extend([
            'site:nosi.gov.eg "قانون الخدمة المدنية" 81 2016',
            'site:caoa.gov.eg "قانون الخدمة المدنية" التعيين',
            'site:mof.gov.eg "قانون الخدمة المدنية" 81 2016',
        ])
    candidates = []
    seen = set()

    # Revalidate previously stored source URLs before fresh discovery. This is a
    # cross-run cache optimization, not a trust shortcut: every URL is fetched
    # again and must pass the current topic-evidence and official-domain gates.
    existing_packet = str(existing or "").split("EXISTING SHEET LEGAL SOURCES:", 1)[0]
    cached_blocks = re.split(r"(?m)^SOURCE\s+\d+\s*$", existing_packet)
    for block in cached_blocks[1:]:
        url_match = re.search(r"(?m)^URL:\s*(https://\S+)", block)
        title_match = re.search(r"(?m)^Title:\s*(.+)$", block)
        cached_url = url_match.group(1).rstrip(").,;") if url_match else ""
        cached_title = title_match.group(1).strip() if title_match else ""
        if cached_url and _allowed(cached_url) and cached_url not in seen:
            seen.add(cached_url)
            candidates.append({"url": cached_url, "title": cached_title or "Previously verified legal source — revalidation required"})

    # Verified official landing documents for the two queue topics. They are
    # still fetched live and must pass the same text/topic evidence checks below.
    normalized_for_seeds = _norm_legal_text(topic)
    seed_urls = []
    if (
        any(term in normalized_for_seeds for term in ("انتهاء الخدمه", "انتهاء الخدمة", "انتهاء خدمه"))
        or ("انتهاء" in normalized_for_seeds and "خدم" in normalized_for_seeds)
        or ("فصل" in normalized_for_seeds and "موظف" in normalized_for_seeds)
    ):
        seed_urls.extend([
            (
                "https://customs.gov.eg/Upload/ECAAdminace/5992cf23-5536-400c-afc0-cb67fa8d3eee.pdf",
                "مصلحة الجمارك المصرية — دليل رسمي يشرح انتهاء الخدمة بقانون الخدمة المدنية رقم 81 لسنة 2016 واللائحة التنفيذية",
            ),
            (
                "https://www.nosi.gov.eg/ar/Lists/NOSILibrary/قانون%20الخدمة%20المدنية%2081%20لسنة%202016.pdf",
                "الهيئة القومية للتأمين الاجتماعي — النص المنشور لقانون الخدمة المدنية رقم 81 لسنة 2016",
            ),
            (
                "https://sis.gov.eg/ar/%D8%A7%D9%84%D8%B1%D8%A6%D8%A7%D8%B3%D8%A9/%D8%B4%D8%A6%D9%88%D9%86-%D8%AF%D8%A7%D8%AE%D9%84%D9%8A%D8%A9/%D8%A7%D9%84%D9%82%D8%B1%D8%A7%D8%B1%D8%A7%D8%AA-%D8%A7%D9%84%D8%B1%D8%A6%D8%A7%D8%B3%D9%8A%D8%A9/%D8%A7%D9%84%D8%B1%D8%A6%D9%8A%D8%B3-%D9%8A%D8%B5%D8%AF%D8%B1-%D9%82%D8%A7%D9%86%D9%88%D9%86-%D9%81%D8%B5%D9%84-%D8%A7%D9%84%D9%85%D9%88%D8%B8%D9%81%D9%8A%D9%86-%D8%A8%D8%BA%D9%8A%D8%B1-%D8%A7%D9%84%D8%B7%D8%B1%D9%8A%D9%82-%D8%A7%D9%84%D8%AA%D8%A3%D8%AF%D9%8A%D8%A8%D9%8A/",
                "الهيئة العامة للاستعلامات — النص المنشور لقانون 135 لسنة 2021 المعدل لقانون الخدمة المدنية",
            ),
            (
                "https://customs.gov.eg/Upload/ECAAdminace/5992cf23-5536-400c-afc0-cb67fa8d3eee.pdf",
                "مصلحة الجمارك المصرية — دليل رسمي يشرح الباب الثامن انتهاء الخدمة بقانون الخدمة المدنية رقم 81 لسنة 2016، والمواد 69 إلى 70 والمواد 168 إلى 185 من اللائحة التنفيذية",
            ),
        ])
    if "انتحال" in normalized_for_seeds:
        seed_urls.extend([
            ("https://aca.gov.eg/News/1550.aspx", "الرقابة الإدارية: انتحال صفة الموظفين العموميين"),
            ("https://cc.gov.eg/heritage/index-entries?book=42&page=10", "محكمة النقض: انتحال صفة كاذبة"),
            ("https://aca.gov.eg/Media/News/2021/12/11/2021-637748484788261346-826.pdf", "هيئة الرقابة الإدارية: استغلال صفة الموظف العام"),
            ("https://manshurat.org/node/14677", "قانون العقوبات رقم 58 لسنة 1937 — الباب العاشر، المواد 155 إلى 157"),
        ])
    if "امتناع" in normalized_for_seeds and "الادارة" in normalized_for_seeds:
        seed_urls.extend([
            (
                "https://media.mof.gov.eg/mof-prd/1152_c9cd45dd74.pdf",
                "وزارة المالية — النص المنشور لقانون مجلس الدولة رقم 47 لسنة 1972، بما في ذلك حكم امتناع الإدارة عن إصدار القرار الواجب",
            ),
            (
                "https://esc.gov.eg/service/%D8%A7%D9%84%D9%82%D8%B3%D9%85-%D8%A7%D9%84%D9%82%D8%B6%D8%A7%D8%A6%D9%8A/",
                "مجلس الدولة المصري — اختصاص القضاء الإداري وحكم الامتناع عن اتخاذ القرار",
            ),
            (
                "https://stg.esc.gov.eg/%D8%A7%D9%84%D9%82%D8%B3%D9%85-%D8%A7%D9%84%D9%82%D8%B6%D8%A7%D8%A6%D9%8A/",
                "مجلس الدولة المصري — القسم القضائي (نطاق فرعي رسمي stg)",
            ),
            (
                "https://mof.gov.eg/ar/legislation/legislation-5fe86ada7bfc600007cc01b8",
                "وزارة المالية — قانون مجلس الدولة رقم 47 لسنة 1972 وحالته التشريعية",
            ),
        ])
    if any(term in normalized_for_seeds for term in ("وظيفه", "الوظيفه", "تعيين", "الخدمه المدنيه")):
        seed_urls.extend([
            (
                "https://www.alamiria.com/Sec/TashTxt?id=MPlhtscJ0oA%3D",
                "الوقائع المصرية عبر الهيئة العامة لشئون المطابع الأميرية — نص تشريعي يبين شغل الوظائف العامة عن طريق التعيين والتعاقد وشروط المسابقات",
            ),
            (
                "https://gothi.gov.eg/documents/%D9%82%D8%A7%D9%86%D9%88%D9%86-%D8%A7%D9%84%D8%AE%D8%AF%D9%85%D8%A9-%D8%A7%D9%84%D9%85%D8%AF%D9%86%D9%8A%D8%A9-%D8%B1%D9%82%D9%85-81-%D9%84%D8%B3%D9%86%D8%A9-2016",
                "الهيئة العامة للمستشفيات والمعاهد التعليمية — نطاق تطبيق قانون الخدمة المدنية رقم 81 لسنة 2016 على الوظائف الحكومية",
            ),
            (
                "https://mof.gov.eg/ar/legislation/legislation-5fe868ed7bfc600007cbeec5",
                "وزارة المالية — قانون الخدمة المدنية رقم 81 لسنة 2016 وحالته المنشورة سارية",
            ),
            (
                "https://www.mwri.gov.eg/wp-content/uploads/2019/12/Civil-Service-Law.pdf",
                "الجريدة الرسمية — قانون الخدمة المدنية رقم 81 لسنة 2016، نسخة منشورة على موقع وزارة الموارد المائية والري",
            ),
            (
                "https://www.esa.gov.eg/files/laws/10.pdf",
                "الجريدة الرسمية — قانون الخدمة المدنية رقم 81 لسنة 2016، نسخة منشورة على موقع وكالة الفضاء المصرية",
            ),
            (
                "https://www.cairo.gov.eg/ar/Monthly%20Publication/%D9%86%D8%B4%D8%B1%D8%A9%20%D9%81%D8%A8%D8%B1%D8%A7%D9%8A%D8%B12019%20.pdf",
                "محافظة القاهرة — نسخة منشورة من قانون الخدمة المدنية في النشرة الرسمية لشهر فبراير 2019",
            ),
            (
                "https://jobs.caoa.gov.eg/",
                "الجهاز المركزي للتنظيم والإدارة — بوابة الوظائف الحكومية، الوظائف التي تشغل بالتعيين والتعاقد ومكتبة قانون الخدمة المدنية",
            ),
            (
                "https://www.caoa.gov.eg/WebForms/laws.aspx",
                "الجهاز المركزي للتنظيم والإدارة — مكتبة قوانين ومبادئ مستقرة، قانون الخدمة المدنية رقم 81 لسنة 2016",
            ),
            (
                "https://aca.gov.eg/News/1625.aspx",
                "هيئة الرقابة الإدارية — الإطار التشريعي لقانون الخدمة المدنية رقم 81 لسنة 2016 وطرق التعيين",
            ),
            (
                "https://sccourt.gov.eg/DjangoPortalResources/Rules_Html/10425_35_105_1_2.html",
                "المحكمة الدستورية العليا — حكم بشأن موضوعية شروط شغل الوظائف العامة ومبدأ الجدارة",
            ),
            (
                "https://customs.gov.eg/Upload/ECAAdminace/54f10188-271f-4255-93f2-2f722a46f244.pdf",
                "الجريدة الرسمية — قانون الخدمة المدنية رقم 81 لسنة 2016، نسخة منشورة على موقع مصلحة الجمارك",
            ),
            (
                "https://www.esa.gov.eg/files/laws/10.pdf",
                "الجريدة الرسمية — قانون الخدمة المدنية رقم 81 لسنة 2016، نسخة منشورة على موقع وكالة الفضاء المصرية",
            ),
            (
                "https://moa.gov.eg/media/i30diigu/%D9%82%D8%A7%D9%86%D9%88%D9%86-%D8%A7%D9%84%D8%AE%D8%AF%D9%85%D8%A9-%D8%A7%D9%84%D9%85%D8%AF%D9%86%D9%8A%D8%A9.pdf",
                "الجريدة الرسمية — قانون الخدمة المدنية رقم 81 لسنة 2016، نسخة منشورة على موقع وزارة الزراعة",
            ),
            (
                "https://www.nosi.gov.eg/ar/Lists/NOSILibrary/قانون%20الخدمة%20المدنية%2081%20لسنة%202016.pdf",
                "قانون الخدمة المدنية رقم 81 لسنة 2016 — الجريدة الرسمية عبر الهيئة القومية للتأمين الاجتماعي",
            ),
            (
                "https://www.cairo.gov.eg/ar/Monthly%20Publication/%D9%86%D8%B4%D8%B1%D8%A9%20%D9%81%D8%A8%D8%B1%D8%A7%D9%8A%D8%B12019.pdf",
                "محافظة القاهرة: نشر رسمي يتضمن قانون الخدمة المدنية رقم 81 لسنة 2016",
            ),
            (
                "https://mof.gov.eg/ar/legislation/legislation-5fe868ed7bfc600007cbeec5",
                "وزارة المالية: قانون الخدمة المدنية رقم 81 لسنة 2016 — الحالة المنشورة للقانون",
            ),
            (
                "https://manshurat.org/node/14678",
                "قانون الخدمة المدنية رقم 81 لسنة 2016 — النص الكامل والمواد المنظمة للتعيين",
            ),
        ])
    if any(term in normalized_for_seeds for term in ("التراث", "الاسكان", "المشروعات")):
        # Use the official State Printing Authority's searchable Official Gazette
        # text pages. The former SIS media mirror intermittently failed TLS
        # validation in GitHub Actions, blocking otherwise relevant primary law.
        seed_urls.extend([
            (
                "https://www.urbanharmony.org/nouh/Upload/Instructions/AttachmentFile/39/rule144for2006.pdf",
                "الجهاز القومي للتنسيق الحضاري — النص المنشور للقانون رقم 144 لسنة 2006 بشأن الحفاظ على التراث المعماري",
            ),
            (
                "https://www.alamiria.com/Sec/TashTxt?id=Enpy6WpQq34%3D",
                "الوقائع المصرية عبر الهيئة العامة لشئون المطابع الأميرية — قرار رئيس مجلس الوزراء رقم 2557 لسنة 2026 بشأن التعويض عن حظر الهدم أو الإضافة للمباني ذات الطراز المعماري المتميز",
            ),
            (
                "https://www.alamiria.com/Sec/TashTxt?id=VtecI23%2Fwuk%3D",
                "الوقائع المصرية عبر الهيئة العامة لشئون المطابع الأميرية — قرار الإسكان رقم 59 لسنة 2026 بشأن سجلات التراث المعماري",
            ),
            (
                "https://www.alamiria.com/Sec/TashTxt?id=xMBP8YqQ7og%3D",
                "الوقائع المصرية عبر الهيئة العامة لشئون المطابع الأميرية — قرار الإسكان رقم 560 لسنة 2025 بشأن التراث المعماري",
            ),
            (
                "https://www.alamiria.com/Sec/TashTxt?id=JQl1UPhm8LM%3D",
                "الوقائع المصرية عبر الهيئة العامة لشئون المطابع الأميرية — قرار الإسكان رقم 518 لسنة 2025 بشأن التراث المعماري",
            ),
        ])
    if any(term in normalized_for_seeds for term in ("الحياة الخاصة", "انتهاك حرمة", "خصوصية")):
        seed_urls.extend([
            (
                "https://www.fra.gov.eg/wp-content/uploads/2025/01/%D9%82%D8%A7%D9%86%D9%88%D9%86-%D8%B1%D9%82%D9%85-175-%D9%84%D8%B3%D9%86%D8%A9-2018-%D8%A8%D8%AA%D8%A7%D8%B1%D9%8A%D8%AE-2018-08-14.pdf",
                "الهيئة العامة للرقابة المالية — نسخة منشورة من القانون رقم 175 لسنة 2018 بشأن مكافحة جرائم تقنية المعلومات",
            ),
            (
                "https://fra.gov.eg/regulations/%D9%82%D8%A7%D9%86%D9%88%D9%86-%D8%B1%D9%82%D9%85-175-%D9%84%D8%B3%D9%86%D8%A9-2018/",
                "الهيئة العامة للرقابة المالية — صفحة القانون رقم 175 لسنة 2018",
            ),
            (
                "https://escc.gov.eg/assets/docs/law-175-2018.pdf",
                "الجريدة الرسمية — القانون رقم 175 لسنة 2018 بشأن مكافحة جرائم تقنية المعلومات، الفصل الثالث والمادة 25",
            ),
            (
                "https://register.cc.gov.eg/publications/159/download",
                "محكمة النقض المصرية — مبدأ قضائي رسمي بشأن الاعتداء على حرمة الحياة الخاصة وفق المادة 309 مكرراً عقوبات",
            ),
        ])
    for url, title in seed_urls:
        if _allowed(url) and url not in seen:
            seen.add(url)
            candidates.append({"url": url, "title": title})

    search_result_count = 0
    rejected_domain_count = 0
    if seed_urls:
        print(
            "Legal research: prioritizing topic-specific official source seeds; "
            f"keeping public-web fallback enabled ({len(seed_urls)} seed(s))."
        )
    # Keep live research within a predictable runtime budget. Earlier versions
    # queried social networks, forums and news pages for every legal topic, then
    # fetched up to 24 candidate URLs; this caused the scheduled pipeline to hit
    # its job timeout without reaching publication. Legal-source verification
    # prioritizes courts, legislation and official Egyptian government sources.
    # General search set: retain courts and the official Gazette publisher,
    # then add explicit government and administrative-decision queries.
    preferred_queries = queries[:6] + queries[8:9] + queries[25:26]
    if any(term in normalized_topic for term in ("الحياة الخاصة", "انتهاك حرمة", "خصوصية")):
        preferred_queries = queries[:6] + queries[8:9] + [
            'site:escc.gov.eg/assets/docs/law-175-2018.pdf "حرمة الحياة الخاصة"',
            'site:register.cc.gov.eg "انتهاك حرمة الحياة الخاصة"',
            'site:fra.gov.eg "حرمة الحياة الخاصة" "قانون 175 لسنة 2018"',
        ]
    elif "انتحال" in normalized_topic:
        preferred_queries = queries[:6] + queries[8:9] + [
            'site:aca.gov.eg "انتحال صفة" موظف عام',
            'site:cc.gov.eg "انتحال صفة كاذبة"',
            'site:sccourt.gov.eg "انتحال صفة" قانون العقوبات',
        ]
    elif "تفتيش" in normalized_topic and any(term in normalized_topic for term in ("هاتف", "موبايل", "محمول")):
        preferred_queries = queries[:6] + queries[8:9] + [
            'site:moj.gov.eg "تفتيش الهاتف" OR "ضبط الهاتف المحمول"',
            'site:cc.gov.eg "تفتيش الهاتف" OR "تفتيش المحمول"',
            'site:sccourt.gov.eg "تفتيش الهاتف" OR "ضبط الهاتف"',
            'site:gov.eg "تفتيش الأجهزة الإلكترونية" OR "ضبط الهاتف المحمول"',
            'site:parliament.gov.eg "قانون الإجراءات الجنائية" "تفتيش"',
        ]
    elif any(term in normalized_topic for term in ("وظيفه", "الوظيفه", "تعيين", "الخدمه المدنيه")):
        preferred_queries = queries[:6] + queries[8:9] + [
            'site:nosi.gov.eg "قانون الخدمة المدنية" 81 2016',
            'site:caoa.gov.eg "قانون الخدمة المدنية" التعيين',
            'site:mof.gov.eg "قانون الخدمة المدنية" 81 2016',
        ]
    preferred_queries.extend([
        f'site:gov.eg "{topic}" قانون OR قرار OR لائحة',
        f'"{topic}" قرار إداري لائحة',
    ])
    queries = list(dict.fromkeys(preferred_queries))[:12]
    for query in queries:
        found = _search(query)
        search_result_count += len(found)
        for item in found:
            url = str(item.get("url", "")).strip()
            if not url or url in seen:
                continue
            if not _allowed(url):
                rejected_domain_count += 1
                continue
            seen.add(url)
            candidates.append({"url": url, "title": str(item.get("title", "")).strip()})

    print(
        "Legal research diagnostics: "
        f"topic={topic!r}; queries={len(queries)}; search_results={search_result_count}; "
        f"whitelisted_candidates={len(candidates)}; rejected_domains={rejected_domain_count}; "
        f"seed_candidates={len(seed_urls)}"
    )

    records = []
    # Seeded topics may carry several official PDFs; cap all live fetches to 12.
    fetch_limit = min(12, max(8, len(seed_urls)))
    for item in candidates[:fetch_limit]:
        url = item["url"]
        body = _fetch(url)
        if not body:
            print(f"Legal research candidate rejected: empty/unreadable source body :: {url}")
            continue
        foreign_signal = _foreign_jurisdiction_signal(url, item.get("title", ""), body)
        if foreign_signal:
            print(f"Legal research candidate rejected: non-Egyptian jurisdiction ({foreign_signal}) :: {url}")
            continue
        evidence = _source_evidence(body, topic)
        if len(evidence) < 30:
            print(f"Legal research candidate rejected: no topic-matched passage :: {url}")
            continue
        searchable = _norm_legal_text(item["title"] + " " + body)
        # Require distinct topic concepts. For phone-search topics, official
        # sources may use ضبط/فحص جهاز محمول instead of the exact editorial wording.
        if not _topic_match_satisfied(topic, searchable):
            print(
                "Legal research candidate rejected: insufficient distinct topic-concept matches "
                f"for {topic!r} :: {url}"
            )
            continue

        domain = _domain(url)
        court = "محكمة النقض" if _host_matches(domain, COURT) else (
            "المحكمة الإدارية العليا" if _host_matches(domain, ADMIN) else domain
        )
        case = _case(body)
        if _host_matches(domain, COURT):
            source_type = "judgment_or_principle"
            # Never invent a case number; a source without one may be cited without a quotation.
            quote = _quote(body, topic) if case else ""
        elif _host_matches(domain, ADMIN):
            # The official State Council website is an institutional source,
            # not a retrieved judicial ruling; classify it accordingly.
            source_type = "official_government_source"
            quote = ""
        elif _host_matches(domain, OFFICIAL_LAWS):
            # A government index page that only reports a law's current status
            # is not the law text and cannot verify its substantive provisions.
            status_only_mof_page = (
                _host_matches(domain, ("mof.gov.eg",))
                and "حالة القانون" in body
                and not re.search(r"(?:المادة|مادة)\s*[（(]?\s*[٠-٩0-9]+", body)
            )
            source_type = "legislation_status_source" if status_only_mof_page else "current_legislation_source"
            quote = ""
        elif _host_matches(domain, OFFICIAL_GOVERNMENT):
            source_type = "official_government_source"
            quote = ""
        elif _host_matches(domain, SECONDARY_LAWS):
            source_type = "secondary_legislation_reference"
            quote = ""
        elif _host_matches(domain, PUBLIC_SOCIAL):
            source_type = "public_social_context_source"
            quote = ""
        else:
            source_type = "secondary_public_context_source"
            quote = ""
        records.append((
            source_type, court, case, _date(body), _effective(body),
            item["title"] or f"مصدر قانوني — {domain}", quote, url, evidence,
        ))
        print(f"Legal research candidate accepted: {domain} :: {url}")
        if len(records) >= 8:
            break

    lines = [
        "LEGAL RESEARCH PACKET — VERIFIED WEB SOURCES ONLY",
        f"Research date: {datetime.now(timezone.utc).date().isoformat()}",
        f"Topic: {topic}",
        "",
        "AUTOMATIC RESEARCH METHOD: topic-first discovery across official sources, legal references, public social posts, and other retrievable HTTPS pages.",
        "SOURCE TRUST RULE: official/court records are primary authority; social posts and other websites are contextual secondary material only. A social account is not authenticated merely because its page was fetched.",
        "LEGAL CITATION RULE: secondary/public sources support general context only. Precise law/article/case numbers and legal quotations still require retrieved primary/official evidence.",
        "WRITER RULES:",
        "- Use only sources retrieved successfully in this run and listed below.",
        "- Prefer the newest effective legislation; check publication and commencement dates.",
        "- If an amendment replaced an older rule, use the current effective rule and explain the change when material.",
        "- Quote only text actually retrieved from a source, max 24 words per source.",
        "- Every judicial quotation must include the verified court and exact case number.",
        "- Never invent a case number, date, quotation, statute number, or legal rule.",
        "- If no verified topic-matched source exists, do not invent a citation; keep the item blocked for legal review.",
        "",
    ]
    if not records:
        print(
            "Legal research final result: BLOCKED; "
            f"topic={topic!r}; candidates={len(candidates)}; no live source passed retrieval and topic-evidence validation."
        )
        lines.append("No sufficiently topic-matched public source was retrieved automatically. Do not invent a legal basis.")
    else:
        print(f"Legal research final result: VERIFIED; topic={topic!r}; sources={len(records)}")
    for index, (kind, source, case, date, effective, title, quote, url, evidence) in enumerate(records, 1):
        lines += [
            f"SOURCE {index}", f"Type: {kind}", f"Court/source: {source}",
            f"Case number: {case or 'N/A'}", f"Date: {date or 'not stated'}",
            f"Effective/publication detail: {effective or 'not stated'}",
            f"Title: {title}", f"Verified short quotation: {quote or 'N/A'}",
            f"URL: {url}", f"VERIFIED SOURCE TEXT (retrieved): {evidence}", "",
        ]
    if existing:
        lines += ["EXISTING SHEET LEGAL SOURCES:", _clean(existing)[:8000]]
    return "\n".join(lines)
