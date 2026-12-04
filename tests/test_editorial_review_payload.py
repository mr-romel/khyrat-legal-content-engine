import json
from types import SimpleNamespace

import editorial_review


def test_review_prompt_bounds_large_research_and_source_inputs(monkeypatch):
    captured = {}

    monkeypatch.setattr(editorial_review, "create_client", lambda api_key: object())
    monkeypatch.setattr(
        editorial_review,
        "_research_web",
        lambda **kwargs: (
            "تقرير بحث قانوني " * 1200,
            [{"title": f"مصدر {i}", "url": f"https://example.com/{i}"} for i in range(100)],
        ),
    )

    response_data = {
        "legal_status": "CLEAR",
        "readability_status": "CLEAR",
        "legal_confidence": "HIGH",
        "readability_score": 90,
        "legal_findings": [],
        "research_sources": [],
        "decision_reason": "لا توجد ملاحظات جوهرية.",
        "facebook_post": "صياغة فيسبوك سليمة.",
        "linkedin_post": "صياغة لينكدإن مهنية. " * 60,
        "facebook_comments": ["تعليق أول", "تعليق ثان", "تعليق ثالث"],
        "linkedin_comments": ["تعليق أول", "تعليق ثان", "تعليق ثالث"],
    }

    def fake_generate(**kwargs):
        captured["prompt"] = kwargs["prompt"]
        return SimpleNamespace(text=json.dumps(response_data, ensure_ascii=False))

    monkeypatch.setattr(editorial_review, "_generate", fake_generate)

    result = editorial_review.review_and_prepare(
        api_key="test-key",
        model="test-model",
        topic="انتهاء خدمة الموظف العام",
        facebook_post="منشور " * 5000,
        facebook_comments=["تعليق " * 2000 for _ in range(7)],
        linkedin_comments=["تعليق " * 2000 for _ in range(7)],
        legal_sources="مصدر قانوني " * 5000,
    )

    prompt = captured["prompt"]
    assert len(prompt) < 40000
    assert "[تم اختصار السياق الزائد للحفاظ على حجم طلب المراجعة]" in prompt
    assert result["legal_status"] == "CLEAR"
    assert len(result["facebook_comments"]) == 3
