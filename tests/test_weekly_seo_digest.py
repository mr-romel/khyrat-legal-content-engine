from build_weekly_seo_digest import build_weekly_digest


def test_weekly_digest_reports_real_search_data_and_internal_link_priorities():
    audit = {
        "blog_url": "https://example.com/",
        "summary": {
            "posts_in_feed": 10,
            "article_pages_audited": 9,
            "posts_without_internal_links": 3,
            "articles_with_duplicate_meta_descriptions": 2,
            "articles_missing_meta_description": 0,
            "articles_missing_canonical": 0,
            "articles_with_noindex": 0,
        },
        "findings": [{"code": "DUPLICATE_TITLE"}],
    }
    growth = {
        "generated_at": "2026-12-03T10:00:00+02:00",
        "site": "https://example.com/",
        "period": {"start": "2026-11-01", "end": "2026-11-28"},
        "measurement": {"clicks": 2, "impressions": 100, "ctr": 0.02, "queries_with_data": 4, "page_two_keywords": 1},
        "url_inspection": {"urls_inspected": 5, "indexed_pass": 2, "not_indexed_or_blocked": 0,
                           "neutral_not_yet_indexed_or_decided": 3, "unknown_or_api_error": 0},
        "page_priorities": {"priorities": [{
            "title": "مقال قانوني",
            "url": "https://example.com/a",
            "priority_score": 20,
            "reasons": ["ADD_CONTEXTUAL_INTERNAL_LINKS"],
            "suggested_internal_links": [{"title": "مقال مرتبط", "url": "https://example.com/b"}],
        }]},
        "page_two_keywords": [{"query": "إجراءات قانونية", "position": 12, "impressions": 40, "article_title": "مقال قانوني"}],
    }
    result = build_weekly_digest(audit, growth)
    assert "مقالات بلا روابط داخلية مكتشفة: 3" in result
    assert "كلمات الصفحة الثانية" in result
    assert "إجراءات قانونية" in result
    assert "رابط داخلي مقترح" in result


def test_weekly_digest_does_not_invent_page_two_keywords():
    result = build_weekly_digest(
        {"summary": {}, "findings": []},
        {"measurement": {}, "url_inspection": {}, "page_priorities": {"priorities": []}, "page_two_keywords": []},
    )
    assert "لا توجد كلمات مخترعة" in result
