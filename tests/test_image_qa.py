from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image
from image_qa import _hard_checks, _build_prompt


def test_final_image_hard_check_accepts_4x5(tmp_path):
    path = tmp_path / "image.jpg"
    Image.new("RGB", (1024, 1280), "white").save(path)
    result = _hard_checks(path)
    assert result["aspect_ratio_ok"] is True
    assert result["width"] == 1024
    assert result["height"] == 1280


def test_final_image_hard_check_rejects_non_4x5(tmp_path):
    path = tmp_path / "image.jpg"
    Image.new("RGB", (1024, 1024), "white").save(path)
    result = _hard_checks(path)
    assert result["aspect_ratio_ok"] is False


def test_qa_prompt_is_context_only_and_never_requires_reference_identity():
    prompt = _build_prompt(
        "نزاع حول توقيع عقد",
        "A realistic office scene showing the disputed contract being reviewed.",
        {"width": 1024, "height": 1280, "aspect_ratio": 0.8, "aspect_ratio_ok": True},
        0,
        "CONTEXT_ONLY",
    )
    assert "identity source" not in prompt
    assert "generated scene must be new" in prompt
    assert "bottom overlay" in prompt
    assert "BRAND OVERLAY RULE" in prompt
    assert "اسال محمود خيرت - محام ومستشار قانوني" in prompt
    assert "No platform-specific icon is used" in prompt
    assert "legal situation" in prompt
    assert "Do not impose an unrequested country" in prompt
    assert "complete visual story" in prompt
    assert "Do NOT require every named supporting object" in prompt
    assert "Missing one specified prop is not a topic mismatch" in prompt
    assert "Do not invent negative constraints" in prompt
    assert "The absence of a person, lawyer, courtroom" in prompt



def test_qa_prompt_explicitly_requires_regeneration_for_anatomy_defects():
    prompt = _build_prompt(
        "نزاع حول توقيع عقد",
        "A present-day contract review scene.",
        {"width": 1024, "height": 1280, "aspect_ratio": 0.8, "aspect_ratio_ok": True},
        0,
        "CONTEXT_ONLY",
    )
    assert "visibly fused limb" in prompt
    assert "impossible" in prompt
    assert "A clearly visible, material anatomy or geometry defect is a valid rejection reason" in prompt



def test_qa_prompt_treats_visible_distortion_as_mandatory_regeneration():
    prompt = _build_prompt(
        "نزاع حول توقيع عقد",
        "A contemporary contract review scene.",
        {"width": 1024, "height": 1280, "aspect_ratio": 0.8, "aspect_ratio_ok": True},
        0,
        "CONTEXT_ONLY",
    )
    assert "visibly fused limb" in prompt
    assert "Numeric scores are advisory signals" in prompt
    assert "ambiguous reflections" in prompt


def test_image_qa_without_key_does_not_block_publication(tmp_path):
    from image_qa import qa_image
    path = tmp_path / "image.jpg"
    Image.new("RGB", (1024, 1024), "white").save(path)
    result = qa_image(api_key="", image_path=str(path), topic="test", image_brief="test")
    assert result["decision"] == "REGENERATE"
    assert "NO_WOMEN_QA_UNAVAILABLE" in result["issues"][0]


def test_image_qa_api_error_is_advisory_not_a_rejection(monkeypatch, tmp_path):
    from image_qa import qa_image
    path = tmp_path / "image.jpg"
    Image.new("RGB", (576, 1024), "white").save(path)

    class BrokenModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("temporary QA outage")

    class BrokenClient:
        models = BrokenModels()

    monkeypatch.setattr("image_qa.genai.Client", lambda **kwargs: BrokenClient())
    result = qa_image(api_key="test-key", image_path=str(path), topic="test", image_brief="test")
    assert result["decision"] == "REGENERATE"
    assert "NO_WOMEN_QA_UNAVAILABLE" in result["issues"][0]
    assert result["qa_policy"] == "NO_WOMEN_OR_UNRELATED_OR_SEVERE_DISTORTION_V1"


def test_image_qa_uses_openverse_metadata_only_when_visual_api_is_unavailable(monkeypatch, tmp_path):
    import json
    from image_qa import qa_image
    path = tmp_path / "scene.jpg"
    Image.new("RGB", (576, 1024), "white").save(path)
    sidecar = path.with_suffix(".jpg.provenance.json")
    sidecar.write_text(json.dumps({
        "source_metadata": {
            "source": "Openverse",
            "title": "Municipal water treatment plant filtration tanks",
            "description": "Industrial water utility facility",
            "tags": ["water", "treatment", "plant", "filtration"]
        }
    }), encoding="utf-8")

    class BrokenModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("Gemini QA unavailable")

    class BrokenClient:
        models = BrokenModels()

    monkeypatch.setattr("image_qa.genai.Client", lambda **kwargs: BrokenClient())
    result = qa_image(
        api_key="test-key",
        image_path=str(path),
        topic="المرفق العام الاقتصادي",
        image_brief="Municipal water treatment plant with filtration tanks and industrial pipes",
    )
    assert result["decision"] == "REGENERATE"
    assert "NO_WOMEN_QA_UNAVAILABLE" in result["issues"][0]


def test_image_qa_metadata_fallback_does_not_reject_without_proven_mismatch(monkeypatch, tmp_path):
    import json
    from image_qa import qa_image
    path = tmp_path / "scene.jpg"
    Image.new("RGB", (576, 1024), "white").save(path)
    path.with_suffix(".jpg.provenance.json").write_text(json.dumps({
        "source_metadata": {
            "source": "Openverse",
            "title": "Police traffic stop at night",
            "description": "Police vehicle and highway",
            "tags": ["police", "traffic", "car"]
        }
    }), encoding="utf-8")

    class BrokenModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("Gemini QA unavailable")

    class BrokenClient:
        models = BrokenModels()

    monkeypatch.setattr("image_qa.genai.Client", lambda **kwargs: BrokenClient())
    result = qa_image(
        api_key="test-key",
        image_path=str(path),
        topic="المرفق العام الاقتصادي",
        image_brief="Municipal water treatment plant with filtration tanks and industrial pipes",
    )
    assert result["decision"] == "REGENERATE"
    assert "NO_WOMEN_QA_UNAVAILABLE" in result["issues"][0]



def test_low_scores_and_missing_secondary_props_are_advisory():
    from image_qa import _apply_lenient_relevance_policy
    result = _apply_lenient_relevance_policy({
        "decision": "REGENERATE",
        "composition_score": 31,
        "relevance_score": 22,
        "overall_score": 28,
        "text_detected": False,
        "issues": ["Composition advisory below 55.", "Relevance advisory below 55.", "Overall advisory below 60."],
        "relevance_findings": ["Some requested still-life props are missing."],
        "composition_findings": ["The composition is not ideal."],
        "advisories": [],
    }, {"aspect_ratio_ok": True})
    assert result["decision"] == "PASS"
    assert result["qa_policy"] == "NO_WOMEN_NO_PUBLIC_FIGURES_OR_UNRELATED_OR_SEVERE_DISTORTION_V2"
    assert "no concrete publication-blocking defect" in result["qa_policy_override"]


def test_policy_does_not_reject_missing_subject_or_secondary_props_without_clear_mismatch():
    from image_qa import _apply_lenient_relevance_policy
    result = _apply_lenient_relevance_policy({
        "decision": "REGENERATE",
        "text_detected": False,
        "issues": ["Missing primary subject (job-vacancy notice)."],
        "relevance_findings": ["Missing specific visual details (red stamp, chair silhouette)."],
        "advisories": [],
    }, {"aspect_ratio_ok": True})
    assert result["decision"] == "PASS"


def test_policy_rejects_explicitly_unrelated_image():
    from image_qa import _apply_lenient_relevance_policy
    result = _apply_lenient_relevance_policy({
        "decision": "REGENERATE",
        "text_detected": False,
        "issues": [],
        "relevance_findings": ["The image is completely unrelated to the topic and has no reasonable connection."],
        "advisories": [],
    }, {"aspect_ratio_ok": True})
    assert result["decision"] == "REGENERATE"


def test_policy_does_not_reject_text_or_format_advisories_alone():
    from image_qa import _apply_lenient_relevance_policy
    text_result = _apply_lenient_relevance_policy({
        "decision": "PASS", "text_detected": True, "issues": [],
        "relevance_findings": [], "advisories": [],
    }, {"aspect_ratio_ok": True})
    ratio_result = _apply_lenient_relevance_policy({
        "decision": "PASS", "text_detected": False, "issues": [],
        "relevance_findings": [], "advisories": [],
    }, {"aspect_ratio_ok": False})
    assert text_result["decision"] == "PASS"
    assert ratio_result["decision"] == "PASS"



def test_policy_rejects_severe_visible_distortion_only():
    from image_qa import _apply_lenient_relevance_policy
    result = _apply_lenient_relevance_policy({
        "decision": "PASS", "text_detected": False,
        "issues": ["The image contains a severe distortion with a visibly fused limb."],
        "relevance_findings": [], "advisories": [],
    }, {"aspect_ratio_ok": True})
    assert result["decision"] == "REGENERATE"


def test_qa_unavailable_withholds_publication(tmp_path):
    from image_qa import qa_image
    path = tmp_path / "image.jpg"
    Image.new("RGB", (576, 1024), "white").save(path)
    result = qa_image(api_key="", image_path=str(path), topic="test", image_brief="test")
    assert result["decision"] == "REGENERATE"
    assert result["qa_policy"] == "NO_WOMEN_OR_UNRELATED_OR_SEVERE_DISTORTION_V1"
    assert "NO_WOMEN_QA_UNAVAILABLE" in result["issues"][0]


def test_policy_rejects_visible_woman_even_when_scene_is_relevant():
    from image_qa import _apply_lenient_relevance_policy
    result = _apply_lenient_relevance_policy({
        "decision": "PASS", "women_detected": True, "issues": [],
        "relevance_findings": ["The scene is relevant."], "advisories": [],
    }, {"aspect_ratio_ok": True})
    assert result["decision"] == "REGENERATE"
    assert "woman or girl" in result["qa_policy_override"].lower()
