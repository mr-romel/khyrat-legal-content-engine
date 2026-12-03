from visibility_standards import build_visibility_brief, build_aso_listing, extract_direct_answer, infer_search_intent
import pytest


def test_visibility_brief_has_four_distinct_tracks_without_fake_metrics():
    brief = build_visibility_brief(
        topic="هل يجوز فصل الموظف في مصر؟",
        content="لا يجوز حسم مشروعية الفصل من مجرد وصف القرار. يجب فحص السبب والنص المنطبق والوقائع والإجراءات.",
        platform="BLOGGER",
        observed_queries=["هل يجوز فصل الموظف في مصر؟"],
    )
    assert brief["search_intent"] == "QUESTION"
    assert brief["seo"]["observed_queries"] == ["هل يجوز فصل الموظف في مصر؟"]
    assert brief["aeo"]["direct_answer"].startswith("لا يجوز")
    assert brief["geo"]["entity_context"] == "مصر"
    assert brief["measurement"]["no_fabricated_metrics"] is True


def test_intent_recognizes_service_and_how_to_queries():
    assert infer_search_intent("محامي قضايا عمالية في القاهرة") == "SERVICE"
    assert infer_search_intent("إزاي أقدم تظلم؟") == "HOW_TO"


def test_aso_google_play_limits_and_draft_only_status():
    result = build_aso_listing(
        app_name="خيرت Marketplace",
        short_description="منصة لإدارة فرص الخدمات القانونية",
        full_description="وصف وظيفي للتطبيق وفق خصائصه الفعلية.",
        platform="google_play",
    )
    assert result["submission_status"] == "DRAFT_ONLY"
    assert result["platform"] == "google_play"


def test_aso_rejects_oversized_app_title():
    with pytest.raises(ValueError, match="30-character"):
        build_aso_listing(
            app_name="هذا اسم تطبيق طويل جدًا ويتجاوز الحد المسموح به",
            short_description="وصف مختصر",
            full_description="وصف كامل",
            platform="google_play",
        )


def test_aso_app_store_keyword_byte_limit():
    with pytest.raises(ValueError, match="100 UTF-8 bytes"):
        build_aso_listing(
            app_name="خيرت",
            short_description="منصة",
            full_description="وصف",
            platform="app_store",
            keywords="قانون،محامي،استشارة،عقود،شركات،عمل،قضايا،حقوق،خدمات،مصر،القاهرة",
        )
