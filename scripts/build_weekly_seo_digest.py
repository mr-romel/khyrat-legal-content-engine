from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any


def build_weekly_digest(audit: dict[str, Any], growth: dict[str, Any]) -> str:
    audit_summary = audit.get("summary", {})
    measurement = growth.get("measurement", {})
    inspection = growth.get("url_inspection", {})
    findings = audit.get("findings", [])
    counts = Counter(item.get("code", "UNKNOWN") for item in findings)
    lines = [
        "# تقرير متابعة SEO وGEO الأسبوعي",
        "",
        f"- تاريخ الإنشاء: {growth.get('generated_at', 'غير متاح')}",
        f"- الموقع: {growth.get('site', audit.get('blog_url', ''))}",
        f"- نافذة قياس Search Console: {growth.get('period', {}).get('start', '')} إلى {growth.get('period', {}).get('end', '')}",
        "",
        "## مؤشرات الأداء",
        "",
        f"- المقالات في Blogger Feed: {audit_summary.get('posts_in_feed', 0)}",
        f"- الصفحات التي فُحصت تقنيًا: {audit_summary.get('article_pages_audited', 0)}",
        f"- نقرات البحث: {measurement.get('clicks', 0)}",
        f"- مرات الظهور: {measurement.get('impressions', 0)}",
        f"- CTR: {round(float(measurement.get('ctr', 0) or 0) * 100, 2)}%",
        f"- استعلامات البحث المرصودة: {measurement.get('queries_with_data', 0)}",
        f"- فرص الصفحة الثانية (مراكز 11–20): {measurement.get('page_two_keywords', 0)}",
        f"- جميع فرص الترتيب المرصودة: {measurement.get('ranking_opportunities', 0)}",
        f"- توزيع المراكز: {measurement.get('ranking_bucket_counts', {})}",
        "",
        "## أهم الإصلاحات الفنية",
        "",
        f"- مقالات بلا روابط داخلية مكتشفة: {audit_summary.get('posts_without_internal_links', 0)}",
        f"- مقالات بوصف Meta مكرر: {audit_summary.get('articles_with_duplicate_meta_descriptions', 0)}",
        f"- مقالات بلا Meta Description: {audit_summary.get('articles_missing_meta_description', 0)}",
        f"- مقالات بلا Canonical: {audit_summary.get('articles_missing_canonical', 0)}",
        f"- مقالات عليها Noindex: {audit_summary.get('articles_with_noindex', 0)}",
        f"- حالات تكرار العناوين: {counts.get('DUPLICATE_TITLE', 0)}",
        f"- حالات تكرار الوصف: {counts.get('DUPLICATE_META_DESCRIPTION', 0)}",
        "",
        "## حالة الفهرسة",
        "",
        f"- روابط فُحصت عبر URL Inspection: {inspection.get('urls_inspected', 0)}",
        f"- PASS: {inspection.get('indexed_pass', 0)}",
        f"- FAIL: {inspection.get('not_indexed_or_blocked', 0)}",
        f"- NEUTRAL: {inspection.get('neutral_not_yet_indexed_or_decided', 0)}",
        f"- UNKNOWN / أخطاء API: {inspection.get('unknown_or_api_error', 0)}",
        "",
        "## أولويات التنفيذ",
        "",
    ]
    priorities = growth.get("page_priorities", {}).get("priorities", [])
    for index, item in enumerate(priorities[:10], 1):
        reasons = ", ".join(item.get("reasons", [])[:5]) or "مراجعة عامة"
        lines.append(f"{index}. **{item.get('title', 'مقال بلا عنوان')}** — درجة الأولوية {item.get('priority_score', 0)}؛ {reasons}")
        lines.append(f"   - {item.get('url', '')}")
        for suggestion in item.get("suggested_internal_links", [])[:2]:
            lines.append(f"   - رابط داخلي مقترح: [{suggestion.get('title', 'مقال مرتبط')}]({suggestion.get('url', '')})")
    if not priorities:
        lines.append("- لا توجد أولويات صفحات في هذه اللقطة.")
    lines += [
        "",
        "## فرص تحسين الترتيب من المركز الأول وما بعد الخمسين",
        "",
    ]
    ranking = growth.get("ranking_opportunities", [])
    if ranking:
        for item in ranking[:50]:
            lines.append(
                f"- **{item.get('query', '')}** — المركز {item.get('position', '')} "
                f"({item.get('ranking_bucket', '')})، ظهور {item.get('impressions', '')}، "
                f"CTR {item.get('ctr_percent', '')}%، المقال: {item.get('article_title') or item.get('page', '')}"
            )
            lines.append(f"  - الإجراء: {item.get('recommended_action', '')}")
    else:
        lines.append("- لم تُسترجع استعلامات كافية من Search Console لهذه الفترة.")
    lines += [
        "",
        "## كلمات الصفحة الثانية",
        "",
    ]
    page_two = growth.get("page_two_keywords", [])
    if page_two:
        for item in page_two[:20]:
            lines.append(
                f"- **{item.get('query', '')}** — المركز {item.get('position', '')}، "
                f"ظهور {item.get('impressions', '')}، المقال: {item.get('article_title') or item.get('page', '')}"
            )
    else:
        lines.append("- لم تُرصد استعلامات كافية في المراكز 11–20 خلال نافذة القياس؛ لا توجد كلمات مخترعة أو تقديرات بديلة.")
    lines += [
        "",
        "## ضوابط قراءة التقرير",
        "",
        "- غياب بيانات الاستعلامات لا يثبت انعدام البحث؛ قد تكون البيانات محدودة أو مخفية بسبب عتبات الخصوصية والعينة.",
        "- NEUTRAL لا تعني أن الصفحة محظورة أو فاشلة في الفهرسة؛ تُقرأ مع coverage_state لكل URL.",
        "- الروابط الداخلية المقترحة مسودات آلية، ويجب التحقق من صلتها الفعلية قبل إضافتها للمقال.",
        "- لا تُعدّل معلومات أو استشهادات قانونية آليًا دون مراجعة قانونية بشرية.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    root = Path("artifacts/seo-audit")
    audit = json.loads((root / "report.json").read_text(encoding="utf-8"))
    growth = json.loads((root / "search-console-growth.json").read_text(encoding="utf-8"))
    digest = build_weekly_digest(audit, growth)
    (root / "weekly-seo-digest.md").write_text(digest, encoding="utf-8")
    print("Weekly SEO/GEO digest created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())