from __future__ import annotations

import hashlib
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from config import load_blogger_config
from sheets import append_row, create_service, ensure_headers, get_values, row_to_dict

CAIRO = ZoneInfo("Africa/Cairo")
TRENDS_URL = "https://trends.google.com/trending/rss?geo=EG"
GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss?hl=ar&gl=EG&ceid=EG:ar"
NEWS_SEARCH_FEEDS = (
    ("https://news.google.com/rss/search?q=%D8%A7%D9%84%D8%A8%D8%B7%D8%A7%D9%82%D8%A9%20%D8%A7%D9%84%D8%AA%D9%85%D9%88%D9%8A%D9%86%D9%8A%D8%A9%20%D9%85%D8%B5%D8%B1&hl=ar&gl=EG&ceid=EG:ar", "Egypt news search: ration cards"),
    ("https://news.google.com/rss/search?q=%D8%B2%D9%8A%D8%A7%D8%AF%D8%A9%20%D8%A7%D9%84%D9%85%D8%B1%D8%AA%D8%A8%D8%A7%D8%AA%20%D9%85%D8%B5%D8%B1&hl=ar&gl=EG&ceid=EG:ar", "Egypt news search: salaries"),
    ("https://news.google.com/rss/search?q=%D8%A7%D9%84%D9%85%D8%B9%D8%A7%D8%B4%D8%A7%D8%AA%20%D9%85%D8%B5%D8%B1&hl=ar&gl=EG&ceid=EG:ar", "Egypt news search: pensions"),
    ("https://news.google.com/rss/search?q=%D8%A3%D9%85%D8%B7%D8%A7%D8%B1%20%D9%85%D8%B5%D8%B1%20%D8%A7%D9%84%D8%B7%D9%82%D8%B3&hl=ar&gl=EG&ceid=EG:ar", "Egypt news search: weather"),
    ("https://news.google.com/rss/search?q=%D8%AA%D8%B9%D8%B7%D9%8A%D9%84%20%D8%A7%D9%84%D8%AF%D8%B1%D8%A7%D8%B3%D8%A9%20%D9%85%D8%B5%D8%B1&hl=ar&gl=EG&ceid=EG:ar", "Egypt news search: school closures"),
    ("https://news.google.com/rss/search?q=%D8%B0%D9%88%D9%8A%20%D8%A7%D9%84%D8%A5%D8%B9%D8%A7%D9%82%D8%A9%20%D9%85%D8%B5%D8%B1&hl=ar&gl=EG&ceid=EG:ar", "Egypt news search: disability rights"),
)
USER_AGENT = "Mozilla/5.0 (compatible; KhyratEgyptTrends/1.0)"

# Map only Egyptian search/news signals to a distinct Egyptian legal question.
# The trend itself is not treated as proof of a legal rule; the main publisher
# must retrieve and validate Egyptian legal sources before drafting.
TREND_MAP = (
    (("بطاقة التموين", "البطاقه التموينيه", "التموين", "بطاقات التموين"), "تحديث بطاقة التموين أو إيقافها: التظلم من الحذف وطلب إعادة الصرف", "الدعم والقرارات الإدارية", "مراجعة قرار الحذف، توثيق الطلب، ومسار التظلم دون افتراض استحقاق غير ثابت"),
    (("زيادة المرتبات", "زياده المرتبات", "الحد الادنى للاجور", "الأجور", "الاجور"), "زيادة المرتبات في مصر: حقوق العامل في الأجر والحد الأدنى للأجور", "قانون العمل والأجور", "تمييز قواعد العاملين بالقطاع الخاص عن المخاطبين بقواعد الوظيفة العامة والتحقق من القرار الساري"),
    (("تقاعد", "المعاشات", "المعاش المبكر", "أصحاب المعاشات", "اصحاب المعاشات"), "المعاشات والتقاعد في مصر: شروط الاستحقاق وتسوية الحقوق التأمينية", "التأمينات الاجتماعية", "شرح المستندات وشروط الاستحقاق والجمع بين المعاش والأجر وفق النص المصري النافذ"),
    (("أمطار", "امطار", "نوة", "الطقس", "الاحوال الجويه", "الأحوال الجوية"), "أضرار الأمطار والسيول في مصر: متى تقوم المسؤولية والتعويض؟", "التعويض والمسؤولية المدنية", "فحص سبب الضرر، واجب الصيانة، علاقة السببية، والتأمين دون افتراض مسؤولية تلقائية"),
    (("تعطيل الدراسة", "تعليق الدراسة", "المدارس", "الطقس غدا"), "تعطيل الدراسة بقرار إداري: الاختصاص وآثار القرار على الطلاب والعاملين", "القانون الإداري", "تمييز القرار الوقائي المؤقت عن القرارات الفردية وبيان طرق الاستعلام والتظلم"),
    (("انهيار منزل", "انهيار عقار", "عقار", "مبنى آيل للسقوط"), "انهيار العقارات في مصر: مسؤولية المالك والمقاول والجهة الإدارية عن الأضرار", "التعويض والمسؤولية المدنية", "حفظ الأدلة والتقارير الفنية وتحديد المسؤولية وفق سبب الانهيار"),
    (("فصل موظف", "انتهاء الخدمة", "جامعة عين شمس", "الانقطاع عن العمل"), "انتهاء خدمة الموظف العام بسبب الانقطاع: الضوابط والضمانات وحق الطعن", "الوظيفة العامة", "التحقق من النص المصري المنطبق والإجراءات والإخطار والاختصاص قبل ذكر أي مادة"),
    (("ذوي الاعاقة", "ذوي الإعاقة", "ذوى الاعاقه", "ذوي الاحتياجات الخاصة"), "حقوق الأشخاص ذوي الإعاقة في العمل والخدمات: التزامات الجهات ووسائل التظلم", "حقوق الأشخاص ذوي الإعاقة", "التحقق من قانون حقوق الأشخاص ذوي الإعاقة المصري والقرارات التنفيذية والجهة المختصة"),
)


def _norm(value: str) -> str:
    text = str(value or "").casefold()
    text = re.sub(r"[إأآٱ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def fetch_egypt_trends() -> list[dict[str, str]]:
    items = []
    feeds = (
        (TRENDS_URL, "Google Trends Egypt"),
        ("https://trends.google.com/trends/trendingsearches/daily/rss?geo=EG", "Google Trends Egypt daily"),
        (GOOGLE_NEWS_RSS_URL, "Google News Egypt"),
        *NEWS_SEARCH_FEEDS,
    )
    for feed_url, source in feeds:
        try:
            response = requests.get(feed_url, headers={"User-Agent": USER_AGENT}, timeout=20)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for node in root.iter():
                if node.tag.rsplit("}", 1)[-1].lower() != "item":
                    continue
                fields = {}
                for child in node:
                    fields[child.tag.rsplit("}", 1)[-1].lower()] = (child.text or "").strip()
                title = fields.get("title", "").strip()
                if title:
                    items.append({
                        "title": title,
                        "traffic": fields.get("approx_traffic", ""),
                        "link": fields.get("link", ""),
                        "pub_date": fields.get("pubdate", ""),
                        "source": source,
                    })
        except Exception as exc:
            print(f"Egypt trend feed unavailable: {source}: {exc}")
    deduped = []
    seen = set()
    for item in items:
        key = _norm(item["title"])
        if key and key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def map_trend_to_legal_topic(trend_title: str) -> dict[str, str] | None:
    normalized = _norm(trend_title)
    for markers, topic, category, angle in TREND_MAP:
        if any(_norm(marker) in normalized for marker in markers):
            return {
                "topic": topic,
                "category": category,
                "angle": angle,
                "trend": trend_title,
            }
    return None


def main() -> int:
    config = load_blogger_config()
    service = create_service(config["service_account_info"])
    sheet_name = config["sheet_range"].split("!", 1)[0]
    ensure_headers(service, config["sheet_id"], sheet_name)
    values = get_values(service, config["sheet_id"], config["sheet_range"])
    headers = values[0] if values else []
    rows = [row_to_dict(row, headers) for row in values[1:]] if values else []

    trends = fetch_egypt_trends()
    if not trends:
        print("Egypt trends feed returned no topics; no queue rows created.")
        return 0

    existing_topics = {_norm(row.get("الموضوع", "")) for row in rows}
    existing_ids = {str(row.get("ID", "")).strip() for row in rows}
    now = datetime.now(CAIRO)
    scheduled = now + timedelta(minutes=20)
    created = 0
    considered = set()

    for trend in trends:
        mapped = map_trend_to_legal_topic(trend["title"])
        if not mapped:
            continue
        topic = mapped["topic"]
        topic_key = _norm(topic)
        if topic_key in considered or topic_key in existing_topics:
            continue
        considered.add(topic_key)
        row_id = "EGTREND-" + hashlib.sha256((now.date().isoformat() + "|" + topic_key).encode("utf-8")).hexdigest()[:14].upper()
        if row_id in existing_ids:
            continue
        notes = (
            "EGYPT_TREND_AUTO_DISCOVERY; "
            f"trend={trend['title']}; traffic={trend.get('traffic', '')}; "
            f"trend_url={trend.get('link', '')}; "
            f"category={mapped['category']}; angle={mapped['angle']}. "
            "Trend is a topic-discovery signal only. Egyptian legal source verification is mandatory."
        )
        append_row(service, config["sheet_id"], sheet_name, {
            "ID": row_id,
            "الموضوع": topic,
            "تاريخ النشر": now.date().isoformat(),
            "ساعة النشر": scheduled.strftime("%H:%M"),
            "نوع الجدولة": "EGYPT_TREND",
            "الحالة": "READY",
            "ملاحظات": notes,
            "المصادر القانونية": "",
        })
        existing_topics.add(topic_key)
        existing_ids.add(row_id)
        created += 1
        print(f"Egypt trend queued: {topic} | trend={trend['title']} | target={scheduled.isoformat()}")

    print(f"Egypt trend discovery complete: fetched={len(trends)}; mapped={len(considered)}; queued={created}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
