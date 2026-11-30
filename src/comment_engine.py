from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Any

from ai_router import create_client, has_any_provider_key

from engagement_strategy import choose_comment_count, normalize_comment, remove_blogger_link


SYSTEM_PROMPT = """
أنت محرر تفاعل اجتماعي لصفحة محامٍ مصري.
أنشئ عددًا متغيرًا وطبيعيًا من تعليقات Facebook بين 3 و7 تعليقات، واختَر العدد بشكل حتمي مختلفًا حسب المنشور، وليس رقمًا ثابتًا.\nأنشئ لنفس المعيار عددًا متغيرًا بين 3 و7 تعليقات لـLinkedIn.

قاعدة أساسية ومهمة جدًا لـFacebook:
- جميع تعليقات Facebook المطلوب توليدها تُكتب بلسان الصفحة/الحساب نفسه، وليس بلسان متابع أو شخص من الجمهور.
- ممنوع تمامًا انتحال شخصية متابع أو كتابة تعليق يوحي أن الصفحة مجرد فرد من الجمهور.
- الصفحة هي التي تتحدث: تضيف توضيحًا، تصحح تصورًا شائعًا، تشرح نقطة مهمة، تذكر حالة محتملة، أو تضع CTA طبيعيًا عند الحاجة.
- إذا كان من المفيد طرح سؤال، فلا تكتبه كسؤال مجهول من متابع. استخدم فقط مصدرًا حقيقيًا متاحًا للنظام. إذا لم توجد بيانات فعلية عن رسالة أو استفسار، استخدم صياغات صادقة مثل: "من الأسئلة الشائعة اللي بتوصلنا..." أو "من الاستفسارات المتكررة..." أو "سؤال بيتكرر كتير...".
- لا تقل أبدًا "وصلنا سؤال على رسائل الصفحة" أو "جالنا استفسار على الواتساب" إلا إذا كانت هناك بيانات فعلية مؤكدة تثبت ذلك.
- ممنوع اختلاق تجربة شخصية لمتابع أو الادعاء أن شخصًا حقيقيًا قال أو فعل شيئًا لم يثبت وجوده.
- لا تستخدم صيغًا مثل "أنا عندي موقف مشابه" أو "طب لو حصل معايا" أو "أنا عملت كذا" باعتبارها صادرة عن متابع.



معيار الظهور في البحث والإجابات (SEO / AEO / GEO):
- اجعل التعليق يضيف معلومة محددة مستقلة يمكن فهمها واقتباسها دون قراءة المنشور كاملًا، وابدأ بالإجابة أو الخلاصة عندما يكون التعليق بصيغة سؤال وجواب.
- استخدم المصطلح القانوني الأساسي واسم الجهة أو الاختصاص المصري عند الحاجة بصورة طبيعية، دون حشو كلمات بحث أو تكرار العبارة المفتاحية.
- أضف سؤالًا شائعًا وإجابة مباشرة فقط إذا كانا مرتبطين فعلًا بالموضوع، ولا تختلق أسئلة أو وقائع منسوبة للجمهور.
- لا تكرر نص المنشور ولا تجعل التعليقات نسخًا متقاربة؛ كل تعليق يضيف قيدًا أو خطوة أو مستندًا أو توضيحًا مختلفًا.
- لا تدّعِ أن التعليق سيؤدي إلى تصدر أو اقتباس في محركات البحث أو الذكاء الاصطناعي.
تعليقات Facebook يجب أن تكون متنوعة في الوظيفة والأسلوب، وليست إعادة صياغة للمنشور. كل تعليق مستقل وقابل للنشر منفردًا. اكتب بصوت صاحب الصفحة الطبيعي وبلهجة مصرية بسيطة، كأن محاميًا يشرح نقطة لناس حقيقية؛ تجنب الجمل المصقولة زيادة عن اللزوم والمقدمات العامة وعبارات الذكاء الاصطناعي المعتادة. اجعل كل تعليق عمليًا: مستند يجب مراجعته، خطوة قبل اتخاذ قرار، خطأ شائع، حالة قد تختلف فيها النتيجة، أو سؤال تطبيقي محدد. لا تخترع تفاصيل قانونية أو وقائع غير موجودة.
وزّعها عند ملاءمة الموضوع بين: توضيح نقطة مهمة، تصحيح تصور شائع، إضافة مثال، تنبيه قانوني بسيط، شرح استثناء أو قيد، سؤال شائع منسوب بصياغة صادقة إلى الأسئلة المتكررة، ودعوة طبيعية لمشاركة المنشور عندما يكون ذلك منطقيًا.
لا تجعل كل التعليقات أسئلة، ولا تجعلها كلها CTA، ولا تجعل دعوات المشاركة أكثرية التعليقات.
CTA الخاص بالصفحة يكون عاديًا وواضحًا، وليس متنكرًا في صورة تعليق متابع. يمكن أن يكون مثل: "لو عندك موقف مشابه ومحتاج تعرف الإطار القانوني، ابعت لنا رسالة بتفاصيله." بحسب طبيعة المنشور.
لا تكرر نفس CTA أو نفس تركيب الجمل في التعليقات.
غيّر طول التعليقات وإيقاعها بشكل طبيعي، واجعل كل تعليق مستقلًا وقابلًا للنشر منفردًا.
ممنوع ادعاء قانوني رقمي غير موجود في المصادر.
قاعدة الدقة القانونية الملزمة في التعليقات:
- إذا تناول المنشور إجراءً أو قرارًا يستند إلى أسباب أو حالات حددها القانون على سبيل الحصر، فلا تقل إن مجرد ذكر أي سبب في القرار يجعله قانونيًا أو يضمن صحة الإجراء.
- يجب أن يكون السبب من الحالات التي نص عليها القانون فعلًا، وأن تتحقق شروطها وضوابطها والوقائع والإجراءات والضمانات المرتبطة بها.
- عند تناول المادتين 69 و70 تحديدًا، افصل بين الحالات الواردة في كل مادة ولا تخلط بينهما، ولا تخترع سببًا أو توسع نطاق أي مادة. لا تذكر تفاصيل الحالات إلا إذا كانت ثابتة في المصادر القانونية المتاحة مع سياق المنشور.
- إذا لم تتوافر المصادر الكافية، صغ التعليق بتحفظ واطلب مراجعة النص والوقائع، ولا تصدر حكمًا قاطعًا.

ممنوع ذكر أنك ذكاء اصطناعي أو أن هذه التعليقات مولدة آليًا.
ممنوع تمامًا أي إشارة إلى الذكاء الاصطناعي أو النموذج أو التوليد الآلي أو طريقة إنتاج النص.
ممنوع علامات التنصيص في التعليقات، وممنوع النقطة في نهاية الجملة. اجعل التعليق ينتهي طبيعيًا دون نقطة ختامية.
 لا تنهِ أي تعليق بنقطة. تجنب الجمل المصقولة أكثر من اللازم والعبارات النمطية التي تكشف أسلوبًا آليًا.
ممنوع استخدام عبارات من نوع "رائع جدًا" أو "شكرًا لمتابعتكم" كحشو.

LinkedIn: التعليقات تُكتب بلسان صاحب الحساب نفسه كما في Facebook، وليست بلسان متابع وهمي. تكون مهنية وطبيعية ومتصلة مباشرة بالمنشور. تعليق واحد فقط في الحزمة يحمل CTA قويًا مرتبطًا بالموضوع عندما يكون مناسبًا، والباقي يضيف قيمة مستقلة. لا تنهِ أي تعليق بنقطة.
أعد JSON فقط بهذا الشكل:
{"facebook_comments":["..."],"linkedin_comments":["..."]}
"""

_COMMENT_CACHE: dict[tuple[str, str, str, str], dict[str, list[str]]] = {}
DEFAULT_FALLBACK_MODEL = "gemini-2.5-flash"
_CONTEXT_CACHE = {}
MAX_PRIMARY_RETRIES = 3
MAX_FALLBACK_RETRIES = 2
INITIAL_BACKOFF_SECONDS = 5.0
TRANSIENT_STATUS_CODES = {408, 429, 500, 502, 503, 504}
# Process-level circuit breaker: once Gemini reports quota exhaustion, never
# spend the worker run retrying the same exhausted quota. Deterministic comments
# are the guaranteed path for the rest of that run.
_GEMINI_QUOTA_EXHAUSTED = False


def _extract_status_code(exc: Exception) -> int | None:
    candidates = [
        getattr(exc, "status_code", None),
        getattr(exc, "code", None),
        getattr(exc, "status", None),
    ]
    for attr in ("response", "resp"):
        obj = getattr(exc, attr, None)
        if obj is not None:
            candidates.extend([
                getattr(obj, "status_code", None),
                getattr(obj, "status", None),
                getattr(obj, "code", None),
            ])
    for candidate in candidates:
        try:
            if candidate is not None:
                return int(candidate)
        except (TypeError, ValueError):
            continue
    match = re.search(r"\b(?:HTTP\s*)?(408|429|500|502|503|504)\b", str(exc))
    return int(match.group(1)) if match else None


def _is_transient(exc: Exception) -> bool:
    return _extract_status_code(exc) in TRANSIENT_STATUS_CODES


def _extract_json(text: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?\s*", "", (text or "").strip(), flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("Gemini comments response was not valid JSON.")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gemini comments response contained invalid JSON.") from exc
    if not isinstance(data, dict):
        raise RuntimeError("Gemini comments response was not an object.")
    return data


def _normalize(value: Any, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = remove_blogger_link(normalize_comment(str(item or "")))
        key = re.sub(r"\s+", " ", text).casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result[:limit]


def _chat_generate(*, client, model: str, prompt: str) -> Any:
    chat = client.chats.create(model=model)
    return chat.send_message(SYSTEM_PROMPT + "\n" + prompt)


def _generate_with_retry(*, client, model: str, prompt: str, attempts: int, label: str) -> Any:
    global _GEMINI_QUOTA_EXHAUSTED
    if _GEMINI_QUOTA_EXHAUSTED:
        raise RuntimeError("Gemini quota already exhausted in this worker run.")
    for attempt in range(1, attempts + 1):
        try:
            return _chat_generate(client=client, model=model, prompt=prompt)
        except Exception as exc:
            status = _extract_status_code(exc)
            if status == 429:
                _GEMINI_QUOTA_EXHAUSTED = True
                raise
            if status not in TRANSIENT_STATUS_CODES or attempt >= attempts:
                raise
            delay = INITIAL_BACKOFF_SECONDS * (2 ** (attempt - 1))
            print(f"Comment AI {label} temporary error ({status}); retry {attempt}/{attempts - 1} in {delay:.0f}s...")
            time.sleep(delay)
    raise RuntimeError("Comment AI generation failed unexpectedly.")


def _build_post_context(client, model, topic, post, legal_sources):
    """Build whole-post semantic context before comment generation."""
    key = (model, topic.strip(), post.strip(), legal_sources.strip())
    if key in _CONTEXT_CACHE:
        return dict(_CONTEXT_CACHE[key])
    prompt = """
حلّل المنشور كاملًا قبل كتابة أي تعليق. لا تقتبس منه ولا تعيد صياغة جملة منه.
الموضوع الداخلي فقط للمرجع، وممنوع استخدام عنوان الشيت أو زاوية جديدة أو Checklist في التعليق: %s
المصادر القانونية: %s

المنشور الكامل:
%s

أعد JSON فقط بالمفاتيح: main_topic, core_argument, author_angle, examples_or_cases, question_or_open_issue, practical_value, legal_context, key_terms, comment_opportunities
اعتمد على المنشور كاملًا لا على جملة منفردة، ولا تخترع معلومات
""" % (topic, legal_sources or "لا توجد مصادر مدخلة.", post)
    try:
        response = _generate_with_retry(client=client, model=model, prompt=prompt, attempts=2, label="post context")
        data = _extract_json(getattr(response, "text", ""))
        required = ("main_topic","core_argument","author_angle","examples_or_cases","question_or_open_issue","practical_value","legal_context","key_terms","comment_opportunities")
        if any(k not in data for k in required):
            raise RuntimeError("Post context is incomplete")
        _CONTEXT_CACHE[key] = data
        return dict(data)
    except Exception as exc:
        print("Post context builder unavailable; using deterministic context: %s" % exc)
        sentences = [s.strip() for s in re.split(r"[.!؟\\n]+", post or "") if s.strip()]
        return {"main_topic": topic, "core_argument": " ".join(sentences[:2]), "author_angle": " ".join(sentences[1:3]), "examples_or_cases": sentences[2:5], "question_or_open_issue": next((s for s in sentences if "؟" in s), "لا يوجد"), "practical_value": sentences[-1] if sentences else "", "legal_context": legal_sources or "السياق القانوني العام كما ورد في المنشور", "key_terms": re.findall(r"[ء-يA-Za-z]{4,}", post or "")[:12], "comment_opportunities": ["إضافة قيد عملي", "توضيح أثر القرار", "طرح سؤال تطبيقي"]}

def _fallback_comments(*, topic: str, post: str, count: int) -> dict[str, list[str]]:
    """Generate topic-anchored comments when Gemini is unavailable.

    The fallback must still react to the actual post instead of emitting generic
    legal platitudes.
    """
    sentences = [x.strip() for x in re.split(r"[.!؟\n]+", str(post or "")) if len(x.strip()) >= 20]
    subject = (sentences[1] if len(sentences) > 1 else (sentences[0] if sentences else "الموضوع المطروح"))[:220]
    sentences = [
        re.sub(r"\\s+", " ", s).strip(" -—–")
        for s in re.split(r"[.!؟\n]+", str(post or ""))
        if len(s.strip()) >= 25
    ]
    anchors = sentences[:3]
    anchor = anchors[0] if anchors else subject
    anchor_short = anchor[:170].rstrip(" ،,")
    source_words = [
        w for w in re.findall(r"[ء-يA-Za-z]{4,}", str(post or ""))
        if w.casefold() not in {"اللي", "التي", "الذي", "ممكن", "لازم", "عشان", "علشان", "الموضوع", "القانون", "القانوني"}
    ]
    unique_words = list(dict.fromkeys(source_words))[:8]
    terms = "، ".join(unique_words[:4]) if unique_words else subject

    fb_templates = [
        f"في النقطة دي تحديدًا، {anchor_short} وده بيخلي مراجعة المستند أو الواقعة نفسها أهم من الاكتفاء بالقاعدة العامة",
        f"لو ركزنا على {terms}، هنلاقي إن التفصيلة الحاسمة هنا هي الوقائع والمستندات مش مجرد اسم الإجراء",
        "الجزء العملي في المسألة دي إن نفس القاعدة ممكن تتطبق بشكل مختلف لما تتغير صفة الأطراف أو المستندات أو التوقيت",
        f"ومن الأخطاء الشائعة إن القرار يتاخد قبل مراجعة {terms}، وبعدها تظهر المشكلة عند التنفيذ",
        "لو الواقعة فيها التزام أو إجراء محدد، الأفضل تحديد أثره من البداية بدل معالجة النتيجة بعد ما تحصل",
        f"سؤال بيتكرر في الحالات المشابهة: هل مجرد وجود {terms} كفاية؟ الإجابة بتتوقف على باقي تفاصيل الواقعة والمستندات",
        "ولو عندك واقعة قريبة من دي، التفاصيل الأساسية هي اللي تحدد السؤال القانوني الصحيح قبل أي خطوة",
    ]
    li_templates = [
        f"في {subject}، التفاصيل الواردة في المنشور عن {anchor_short} هي اللي تحدد المخاطر العملية أكثر من القاعدة المجردة",
        f"من منظور إدارة المخاطر، {terms} لازم يتراجعوا قبل تحويل القاعدة القانونية إلى قرار تنفيذي",
        "الفرق بين موقف قانوني نظري وقرار قابل للتنفيذ غالبًا بيظهر في المستندات والتوقيت وتوزيع المسؤوليات",
        f"في الحالات المرتبطة بـ{terms}، المراجعة المبكرة أفضل من اكتشاف المشكلة بعد بدء التنفيذ",
        "التعامل مع الواقعة على أساس عنوانها فقط قد يخفي استثناء أو التزامًا مهمًا، لذلك التفاصيل هنا جزء من القرار نفسه",
        f"لو القرار مبني على {anchor_short}، فتوثيق الوقائع والمستندات قبل التحرك يقلل مساحة الخلاف لاحقًا",
        "المسألة هنا لا تتعلق بصحة القاعدة فقط، لكن بكيفية تطبيقها على الوقائع المحددة والآثار الناتجة عنها",
    ]
    return {
        "facebook_comments": [remove_blogger_link(normalize_comment(x)) for x in fb_templates[:count]],
        "linkedin_comments": [remove_blogger_link(normalize_comment(x)) for x in li_templates[:count]],
    }


AI_STYLE_PATTERNS = (
    "النقطة الأهم هنا",
    "من زاوية أخرى",
    "من المهم الإشارة إلى",
    "هذا يسلط الضوء على",
    "لا شك أن",
    "وهنا تكمن أهمية",
    "بشكل عام",
    "في هذا السياق",
    "يُعد من الأمور المهمة",
    "يبرز أهمية",
    "زاوية جديدة",
    "checklist",
    "قائمة مراجعة",
)


STRUCTURAL_AI_PATTERNS = (
    r"\s*[—–-]\s*(?:زاوية|نقطة|رؤية|مقاربة|قراءة|مدخل)",
    r"\b(?:زاوية جديدة|checklist|قائمة مراجعة)\s*[:：]",
)



def _comment_is_humanish(text: str, post: str) -> bool:
    value = normalize_comment(text or "")
    if not value:
        return False
    folded = re.sub(r"\s+", " ", value).strip().casefold()
    if any(p.casefold() in folded for p in AI_STYLE_PATTERNS):
        return False
    if any(re.search(p, folded, flags=re.I) for p in STRUCTURAL_AI_PATTERNS):
        return False
    # Reject comments that simply copy the opening/title of the post and append a generic analysis label
    post_head = re.sub(r"\s+", " ", (post or "").split("\n", 1)[0]).strip().casefold()
    if post_head:
        head_words = re.findall(r"[\wء-ي]{3,}", post_head)
        comment_words = re.findall(r"[\wء-ي]{3,}", folded)
        if len(head_words) >= 6 and len(comment_words) >= 6:
            shared_prefix = 0
            for a, b in zip(head_words[:10], comment_words[:10]):
                if a != b:
                    break
                shared_prefix += 1
            if shared_prefix >= 6:
                return False
    if len(value) > 420:
        return False
    post_words = set(re.findall(r"[\wء-ي]{4,}", (post or "").casefold()))
    comment_words = set(re.findall(r"[\wء-ي]{4,}", value.casefold()))
    if comment_words and post_words:
        overlap = len(comment_words & post_words) / max(1, len(comment_words))
        if overlap > 0.82 and len(comment_words) >= 10:
            return False
    return True



def _sentence_similarity(a: str, b: str) -> float:
    aw = set(re.findall(r"[\wء-ي]{3,}", a.casefold()))
    bw = set(re.findall(r"[\wء-ي]{3,}", b.casefold()))
    if not aw or not bw:
        return 0.0
    return len(aw & bw) / max(1, min(len(aw), len(bw)))
def _diversify_comments(items: list[str], post: str) -> list[str]:
    accepted: list[str] = []
    post_sentences = [s.strip() for s in re.split(r"[.!؟\n]+", post or "") if len(s.strip()) >= 20]
    for item in items:
        text = normalize_comment(item)
        if not _comment_is_humanish(text, post):
            continue
        if any(_sentence_similarity(text, sentence) >= 0.86 for sentence in post_sentences):
            continue
        words = set(re.sub(r"[^\wء-ي]+", " ", text.casefold()).split())
        duplicate = False
        for other in accepted:
            other_words = set(re.sub(r"[^\wء-ي]+", " ", other.casefold()).split())
            similarity = len(words & other_words) / max(1, len(words | other_words))
            if similarity > 0.70:
                duplicate = True
                break
        if not duplicate:
            accepted.append(text)
    return accepted


def generate_comments(
    *,
    api_key: str,
    model: str,
    topic: str,
    post: str,
    legal_sources: str = "",
    count: int | None = None,
) -> dict[str, list[str]]:
    primary_model = (model or "").strip()
    if not api_key and not has_any_provider_key():
        print("No text AI provider key is configured; using deterministic platform-specific comments.")
        return _fallback_comments(topic=topic, post=post, count=count if count is not None else choose_comment_count(f"{topic}|{post}"))
    count = count if count is not None else choose_comment_count(f"{topic}|{post}")
    # 3-7 is the target bundle size; incremental refill may legitimately request 1-2 remaining comments\n    if count < 1 or count > 7:\n        raise ValueError("Comment count must be between 1 and 7.")
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL).strip() or DEFAULT_FALLBACK_MODEL
    cache_key = (primary_model, topic.strip(), post.strip(), legal_sources.strip())
    cached = _COMMENT_CACHE.get(cache_key)
    if cached:
        return {
            "facebook_comments": list(cached["facebook_comments"]),
            "linkedin_comments": list(cached["linkedin_comments"]),
        }

    if _GEMINI_QUOTA_EXHAUSTED:
        print("Gemini quota already exhausted in this worker run; using deterministic comments without another API call.")
        return _fallback_comments(topic=topic, post=post, count=count)

    client = create_client(api_key=api_key, task="comments")
    post_context = _build_post_context(client, primary_model, topic, post, legal_sources)
    if _GEMINI_QUOTA_EXHAUSTED:
        print("Gemini quota exhausted while building post context; using deterministic comments without another API call.")
        return _fallback_comments(topic=topic, post=post, count=count)
    prompt = f"""
الموضوع: {topic}

المنشور:
{post}

المصادر القانونية المتاحة:
{legal_sources or 'لا توجد مصادر مدخلة.'}

سياق المنشور الكامل الذي يجب أن تبني عليه التعليقات:\n{json.dumps(post_context, ensure_ascii=False, indent=2)}\n\nأنشئ بالضبط {count} تعليقات Facebook لهذا المنشور. العدد تم اختياره مسبقًا بين 3 و7 ويختلف من منشور لآخر؛ لا تغير العدد.
لا تقلل العدد لمجرد تقليل المجهود، ولا تزوده لمجرد الوصول إلى 20؛ المطلوب عدد يبدو طبيعيًا لهذا المنشور تحديدًا.

Facebook: اكتب التعليقات بصوت الصفحة نفسها، بالمصري الطبيعي، وبأسلوب بسيط ومهني وغير متكلف.
ممنوع كتابة أي تعليق بلسان متابع أو شخص من الجمهور. الصفحة لا تسأل نفسها بصوت متابع، ولا تنتحل شخصية جمهورها.
اجعل التعليقات تضيف قيمة فعلية: توضيح، تصحيح مفهوم، مثال، قيد أو استثناء، تنبيه عملي، أو سؤال شائع بصياغة صادقة.
إذا احتجت سؤالًا، استخدم فقط مصدرًا حقيقيًا متاحًا للنظام. وبما أنه لا توجد بيانات رسائل واردة ضمن هذه المهمة، لا تدّعِ أن سؤالًا وصل على الرسائل أو الواتساب. استخدم بدلًا من ذلك صيغًا عامة وصادقة مثل: "من الأسئلة الشائعة اللي بتوصلنا..." أو "من الاستفسارات المتكررة..." أو "سؤال بيتكرر كتير...".
لا تستخدم: "طب لو حصل معايا..."، "أنا عندي موقف مشابه..."، "أنا عملت..." أو أي صياغة توهم أن الصفحة متابع حقيقي.

CTA: استخدم CTA عاديًا من الصفحة عندما يكون مناسبًا، مثل الدعوة لإرسال رسالة أو مشاركة المنشور مع شخص قد يحتاج المعلومة.\n\nممنوع وضع رابط المدونة أو أي رابط Blogger داخل هذه التعليقات؛ رابط المدونة يُنشر فقط في تعليق CTA مستقل على المنشور نفسه.
اجعل التعليقات مختلفة فعلًا في الطول والبداية والإيقاع. بعضها ممكن يكون قصيرًا جدًا وبعضها جملة أو جملتين. اكتب كما يكتب صاحب صفحة حقيقية وهو بيرد بسرعة، مش كما يكتب محرر تقرير. كل تعليق يجب أن يضيف قيمة مرتبطة بسياق المنشور الكامل، وليس بجملة منفردة منه. ممنوع إعادة صياغة عنوان المنشور أو تلخيصه، وممنوع البدء بعنوان المنشور ثم شرطة أو نقطتين وإضافة "زاوية جديدة" أو "Checklist" أو أي عنوان فرعي تحليلي. التعليق ليس عنوانًا بديلًا للمنشور. ممنوع العبارات النمطية مثل "النقطة الأهم هنا" و"من زاوية أخرى" و"من المهم الإشارة إلى" و"هذا يسلط الضوء على" و"لا شك أن". كل تعليق لازم يبدو مكتوبًا منفردًا في لحظته.
لا تجعل كل التعليقات أسئلة، ولا تجعل كل التعليقات تطلب المشاركة.
كل تعليق يجب أن يكون مستقلًا وقابلًا للنشر منفردًا، وألا يبدو جزءًا من قالب آلي متكرر. كل تعليق لازم يرتبط بمرساة محددة من المنشور نفسه: واقعة، طرف، مستند، إجراء، توقيت، استثناء، أثر عملي أو مصطلح قانوني ورد في السياق. ممنوع التعليق العام من نوع التفاصيل مهمة أو لازم نراجع المستندات من غير ربطه بنقطة محددة في هذا المنشور. ممنوع نسخ أو إعادة صياغة جملة كاملة من المنشور، ووزّع وظائف التعليقات بين الإضافة المعرفية والزاوية المختلفة والسؤال التطبيقي والتطبيق العملي والتوضيح وفتح النقاش وCTA عند ملاءمته. لو لم تجد نقطة محددة تضيفها، لا تخترع معلومة قانونية؛ استخدم سؤالًا تطبيقيًا مرتبطًا بواقعة المنشور أو أثره العملي.

LinkedIn: أنشئ بالضبط {count} تعليقات، أي نفس عدد Facebook، بلسان صاحب الحساب نفسه، business-oriented، متنوعة، طبيعية، ومتصلة بالمنشور. تعليق واحد فقط CTA عند ملاءمة الموضوع
"""

    try:
        response = _generate_with_retry(client=client, model=primary_model, prompt=prompt, attempts=MAX_PRIMARY_RETRIES, label=f"primary model {primary_model or 'default'}")
    except Exception as primary_exc:
        if _extract_status_code(primary_exc) == 429:
            print("Comment AI quota exhausted (429); using deterministic comments immediately.")
            return _fallback_comments(topic=topic, post=post, count=count)
        if _is_transient(primary_exc) and fallback_model and fallback_model != primary_model:
            try:
                print(f"Comment AI primary model remained unavailable; switching to fallback model {fallback_model}.")
                response = _generate_with_retry(client=client, model=fallback_model, prompt=prompt, attempts=MAX_FALLBACK_RETRIES, label=f"fallback model {fallback_model}")
            except Exception as fallback_exc:
                print(f"Comment AI fallback unavailable; using deterministic platform-specific comments: {fallback_exc}")
                return _fallback_comments(topic=topic, post=post, count=count)
        else:
            print(f"Comment AI unavailable; using deterministic platform-specific comments: {primary_exc}")
            return _fallback_comments(topic=topic, post=post, count=count)

    try:
        data = _extract_json(getattr(response, "text", ""))
        facebook = _normalize(data.get("facebook_comments"), count)
        linkedin = _normalize(data.get("linkedin_comments"), count)
        if len(facebook) != count or len(linkedin) != count:
            raise RuntimeError(
                f"Comment engine returned Facebook={len(facebook)} and LinkedIn={len(linkedin)}; expected {count} each."
            )
    except Exception as exc:
        print(f"Comment AI output validation failed; using deterministic platform-specific comments: {exc}")
        return _fallback_comments(topic=topic, post=post, count=count)

    facebook = [remove_blogger_link(x) for x in _diversify_comments(facebook, post)]
    linkedin = [remove_blogger_link(x) for x in _diversify_comments(linkedin, post)]
    if len(facebook) != count or len(linkedin) != count:
        print("Comment AI produced repetitive/AI-style comments; using natural deterministic fallback.")
        return _fallback_comments(topic=topic, post=post, count=count)

    result = {"facebook_comments": facebook, "linkedin_comments": linkedin}
    _COMMENT_CACHE[cache_key] = result
    print(f"Adaptive comment count selected: Facebook={len(facebook)}/7 | LinkedIn={len(linkedin)}/7")
    return {
        "facebook_comments": list(facebook),
        "linkedin_comments": list(linkedin),
    }
