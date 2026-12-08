from blogger_publisher import build_blogger_post_payload


def test_blogger_post_payload_uses_valid_comment_enum():
    payload = build_blogger_post_payload("عنوان", "<p>محتوى</p>", ["قانون مصر"])
    assert "readerComments" not in payload
    assert payload["title"] == "عنوان"
    assert payload["labels"] == ["قانون مصر"]
    assert "readerComments" not in {key: value for key, value in payload.items() if value == "allow"}


def test_blogger_labels_obey_utf8_byte_budget():
    from blogger_publisher import normalize_blogger_labels

    labels = normalize_blogger_labels([
        "ترند مصر", "مستجدات قانونية", "قانون مصر", "اسأل محمود",
        "كاميرات مراقبة الحضانات", "قانون الحضانات في مصر",
        "شروط ترخيص الحضانة", "القرارات الوزارية للحضانات", "غرامات الحضانات",
    ])
    assert labels
    assert sum(len(label.encode("utf-8")) for label in labels) <= 180


def test_blogger_labels_obey_utf8_byte_budget():
    from blogger_publisher import normalize_blogger_labels

    labels = normalize_blogger_labels([
        "ترند مصر", "مستجدات قانونية", "قانون مصر", "اسأل محمود",
        "كاميرات مراقبة الحضانات", "قانون الحضانات في مصر",
        "شروط ترخيص الحضانة", "القرارات الوزارية للحضانات", "غرامات الحضانات",
    ])
    assert labels
    assert sum(len(label.encode("utf-8")) for label in labels) + len(labels) - 1 <= 180


def test_article_schema_uses_blogger_safe_microdata_and_canonical_author_profile():
    from blogger_publisher import build_article_html

    content = build_article_html(
        "عنوان قانوني", "موضوع", "نص قانوني", "", "", [],
        article={"lead": "مقدمة", "meta_description": "وصف قانوني", "sections": []},
    )
    assert 'itemscope itemtype="https://schema.org/BlogPosting"' in content
    assert 'itemprop="author"' in content
    assert 'itemtype="https://schema.org/Person"' in content
    assert 'https://askmahmoudkhyrat.blogspot.com/p/blog-page_03.html' in content
    assert 'https://www.youtube.com/channel/UCc6NY-Y6w7can5GdTtLVtMA' in content
    assert 'itemprop="datePublished"' in content
    assert 'itemprop="dateModified"' in content
    assert 'itemprop="publisher"' in content
    assert 'itemprop="inLanguage" content="ar-EG"' in content
    assert 'itemprop="articleSection"' in content
    assert "<script" not in content.lower()


def test_official_profile_page_schema_connects_youtube_identity():
    import json
    from blogger_site_setup import PAGES

    about = next(page for page in PAGES if page["title"] == "من نحن")
    raw = about["content"].split('type="application/ld+json">', 1)[1].split("</script>", 1)[0]
    schema = json.loads(raw)
    person = schema["mainEntity"]
    assert person["name"] == "محمود خيرت رجب"
    assert "https://www.youtube.com/channel/UCc6NY-Y6w7can5GdTtLVtMA" in person["sameAs"]
    assert "https://www.facebook.com/AskMahmoudNow" in person["sameAs"]
    assert "https://www.linkedin.com/in/mahmoud-khyrat" in person["sameAs"]


def test_canonical_identity_page_has_profilepage_person_entity():
    from blogger_site_setup import PAGES

    identity = next(page for page in PAGES if page["title"] == "هوية اسأل محمود")
    assert '"@type":"ProfilePage"' in identity["content"]
    assert '"@type":"Person"' in identity["content"]
    assert 'blog-page_03.html#person' in identity["content"]
    assert "facebook.com/AskMahmoudNow" in identity["content"]
    assert "linkedin.com/in/mahmoud-khyrat" in identity["content"]
    assert "youtube.com/channel/UCc6NY-Y6w7can5GdTtLVtMA" in identity["content"]



def test_legal_source_links_are_verified_and_open_in_a_new_tab():
    from blogger_publisher import build_article_html

    packet = """LEGAL RESEARCH PACKET — VERIFIED WEB SOURCES ONLY
SOURCE 1
Type: current_legislation_source
Court/source: elpai.idsc.gov.eg
Case number: N/A
Date: not stated
Title: بوابة التشريعات المصرية
URL: https://elpai.idsc.gov.eg/GeneralSearch/LegalDatabases?tab=legislation
SOURCE 2
Type: current_legislation_source
Court/source: untrusted.example
Case number: N/A
Date: not stated
Title: مصدر غير موثوق
URL: https://untrusted.example/fake-law
"""
    content = build_article_html(
        "عنوان قانوني", "موضوع", "نص قانوني", "", packet, [],
        article={"lead": "مقدمة", "meta_description": "وصف", "sections": [
            {"heading": "التفاصيل", "body": "شرح"}
        ]},
    )
    assert 'href="https://elpai.idsc.gov.eg/GeneralSearch/LegalDatabases?tab=legislation" target="_blank" rel="noopener noreferrer"' in content
    assert "untrusted.example" not in content


def test_normalize_blogger_labels_caps_at_four_by_default():
    from blogger_publisher import normalize_blogger_labels

    labels = normalize_blogger_labels(
        ["قانون مصر", "قانون العمل", "الفصل التعسفي", "التعويضات", "إجراءات التقاضي"]
    )
    assert labels == ["قانون مصر", "قانون العمل", "الفصل التعسفي", "التعويضات"]


def test_answer_first_precedes_author_social_byline():
    from blogger_publisher import build_article_html

    article = {
        "title": "اختبار ترتيب الإجابة",
        "meta_description": "وصف قانوني موجز يوضح المسألة والإجابة العملية للقارئ",
        "lead": "هذه هي الإجابة القانونية المختصرة التي يجب أن تظهر أولًا.",
        "sections": [{"heading": "التفاصيل", "body": "تفاصيل قانونية."}],
        "faq": [],
        "keywords": ["قانون مصر"],
    }
    rendered = build_article_html(
        title=article["title"],
        topic="قانون مصر",
        post="",
        image_url="",
        legal_sources="",
        related=[],
        article=article,
    )
    assert rendered.index('class="answer-first"') < rendered.index('class="article-byline"')
