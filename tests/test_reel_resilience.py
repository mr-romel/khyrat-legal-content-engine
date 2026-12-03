from __future__ import annotations

import ssl
import time
import urllib.error
from pathlib import Path

import reel_pipeline


def test_urlopen_retries_transient_tls_eof(monkeypatch):
    calls = []
    expected = object()

    def flaky_urlopen(request, timeout):
        calls.append((request, timeout))
        if len(calls) == 1:
            raise urllib.error.URLError(ssl.SSLEOFError("EOF occurred in violation of protocol"))
        return expected

    monkeypatch.setattr(reel_pipeline.urllib.request, "urlopen", flaky_urlopen)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)

    result = reel_pipeline._urlopen_with_retry(object(), timeout=5, attempts=3)

    assert result is expected
    assert len(calls) == 2
    assert calls[0][1] == 5


def test_edge_tts_is_absent_from_source_and_production_dependencies():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8").casefold()
    for requirements_file in ("requirements-reel.txt", "requirements-worker.txt"):
        requirements = Path(requirements_file).read_text(encoding="utf-8").casefold()
        assert "edge-tts" not in requirements
    assert "edge_tts" not in source
    assert "generate_edge_arabic_tts_audio" not in source
    assert "ar-eg-shakirneural" not in source
    assert "generate_google_cloud_arabic_tts_audio" in source

def test_narration_pause_cleanup_does_not_use_atempo():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    assert "def _trim_excess_narration_pauses" in source
    assert "silenceremove=" in source
    assert "atempo=" not in source
    assert "speech_rate_unchanged=true" in source



def test_reel_tts_fails_closed_when_both_approved_neural_providers_fail(monkeypatch, tmp_path):
    calls = []
    def fail_gemini(*args, **kwargs):
        calls.append("gemini")
        raise RuntimeError("duration outside allowed range")
    def fail_google(*args, **kwargs):
        calls.append("google")
        raise RuntimeError("HTTP 403 Forbidden")
    monkeypatch.setattr(reel_pipeline, "generate_gemini_tts_audio", fail_gemini)
    monkeypatch.setattr(reel_pipeline, "generate_google_cloud_arabic_tts_audio", fail_google)
    try:
        reel_pipeline.generate_reel_narration_with_fallbacks(
            "key", {}, "نص مصري تجريبي", [], tmp_path / "voice.mp3"
        )
    except RuntimeError as exc:
        assert "EXPRESSIVE_TTS_UNAVAILABLE" in str(exc)
        assert "robotic/system voices are disabled" in str(exc)
    else:
        raise AssertionError("TTS must fail closed rather than substitute a robotic voice")
    assert calls == ["gemini", "google"]

def test_reel_narration_accepts_34_9_seconds_without_speed_change(monkeypatch, tmp_path):
    audio = tmp_path / "gemini-voice.wav"
    audio.write_bytes(b"test-audio")
    monkeypatch.setattr(reel_pipeline, "_media_duration", lambda _path: 34.9)

    result = reel_pipeline.fit_reel_narration_duration(audio)

    assert result == audio
    assert reel_pipeline.REEL_CONTENT_MAX_SECONDS >= 34.9


def test_reel_narration_still_rejects_audio_over_hard_content_limit(monkeypatch, tmp_path):
    audio = tmp_path / "overlong-voice.wav"
    audio.write_bytes(b"test-audio")
    monkeypatch.setattr(reel_pipeline, "_media_duration", lambda _path: 35.6)

    try:
        reel_pipeline.fit_reel_narration_duration(audio)
        assert False, "Narration beyond the hard content limit must be rejected"
    except RuntimeError as exc:
        assert "hard maximum" in str(exc)


def test_reel_generation_uses_persistent_qa_approved_scene_image_cache():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    assert "REEL_IMAGE_CACHE_DIR" in source
    assert "generated/reel_image_cache" in source
    assert "scene_cache_hit=" in source
    assert "scene_cache_saved=" in source
    assert 'meta.get("qa", {}).get("decision") == "PASS"' in source
    assert 'meta.get("image_sha256") == cached_sha' in source


def test_image_provider_retries_use_longer_backoff_and_extended_timeout():
    source = Path("src/image_generator.py").read_text(encoding="utf-8")
    assert source.count("range(1, 6)") >= 2
    assert source.count("retry {attempt + 1}/5") >= 2
    assert "min(5 * (2 ** (attempt - 1)), 40)" in source
    assert 'REEL_IMAGE_PROVIDER_TIMEOUT_SECONDS", "120"' in source


def test_external_tts_retries_use_longer_exponential_backoff():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    assert "attempts: int = 5" in source
    assert "min(3 * (2 ** (attempt - 1)), 45)" in source
    assert "min(3 * (2 ** (attempt - 1)), 30)" in source


def test_image_qa_rejection_regenerates_and_blocks_unverified_images():
    main_source = Path("src/main.py").read_text(encoding="utf-8")
    assert "for attempt_number in range(1, attempt_limit + 1)" in main_source
    assert "MAX_IMAGE_QA_ATTEMPTS = 6" in main_source
    assert "build_image_regeneration_brief(visual_description, regeneration_notes)" in main_source
    assert 'image_qa_status = "QA_REJECTED"' in main_source
    assert "IMAGE SEMANTIC QA: rejected attempt" in main_source
    assert "IMAGE SEMANTIC QA: PASS" in main_source
    assert "IMAGE_QA_UNAVAILABLE_BLOCKED" in main_source
    assert "IMAGE_QA_REJECTED_BLOCKED" in main_source
    assert "IMAGE_QA_BLOCKED" in main_source


def test_image_generation_failure_blocks_publication_without_generic_fallback():
    main_source = Path("src/main.py").read_text(encoding="utf-8")
    assert "create_generic_legal_fallback_image(" not in main_source
    assert "GENERIC_LEGAL_FALLBACK_ACCEPTED" not in main_source
    assert '"Image Mode": "IMAGE_REQUIRED_BLOCKED"' in main_source
    assert '"الحالة": "FAILED"' in main_source
    assert "IMAGE_REQUIRED_BLOCKED: no topic-specific" in main_source




def test_scheduled_catch_up_processes_every_due_row_and_isolates_failures():
    source = Path("src/run_main.py").read_text(encoding="utf-8")
    assert "KHYRAT_CATCH_UP_ALL_DUE" in source
    assert "selected_rows = sorted(" in source
    assert "for row_number, row in selected_rows:" in source
    assert "CATCH_UP_ROW_FAILED" in source
    assert "continuing with remaining due rows" in source
    assert "CATCH_UP_SUMMARY" in source

def test_remotion_reel_uses_existing_scenes_audio_and_single_branded_outro():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    renderer = Path("src/remotion_renderer.py").read_text(encoding="utf-8")
    composition = Path("remotion/src/Reel.tsx").read_text(encoding="utf-8")

    assert "scenes=scenes" in source
    assert "voice_audio=tts_audio" in source
    assert "slogan_audio=slogan_audio" in source
    assert "render_reel_with_remotion(" in source
    assert "scene_props" in renderer
    assert "voiceAudio" in renderer and "sloganAudio" in renderer
    assert "logo" in renderer
    assert "خليك فاكر دايما ... اسأل محمود" in source
    assert "REEL_STAGE renderer=REMOTION" in renderer
    assert "build_fast_fallback_reel(" not in source


def test_remotion_is_the_only_reel_compositor_and_fails_closed():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    renderer = Path("src/remotion_renderer.py").read_text(encoding="utf-8")
    composition = Path("remotion/src/Reel.tsx").read_text(encoding="utf-8")

    assert "def stitch_video_in_15s_segments(" not in source
    assert "MoneyPrinterTurbo" not in source
    assert "REMOTION_RENDER_FAILED" in renderer
    assert "REMOTION_OUTPUT_INVALID" in renderer
    assert "raise RuntimeError" in renderer
    assert "Sequence" in composition
    assert "interpolate(" in composition
    assert "Audio" in composition
    assert "subtitles.map" in composition


def test_gemini_array_response_uses_deterministic_reel_fallback(monkeypatch):
    from types import SimpleNamespace

    class FakeModels:
        def generate_content(self, **_kwargs):
            return SimpleNamespace(text='["not", "an", "object"]')

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(reel_pipeline.genai, "Client", lambda **_kwargs: FakeClient())
    monkeypatch.delenv("REEL_SKIP_GEMINI", raising=False)
    post = (
        "المرفق العام الاقتصادي يقدم خدمات أساسية للجمهور من خلال تنظيم مستمر يخضع لقواعد قانونية محددة. "
        "ويجب التمييز بين طبيعة الخدمة العامة والنشاط التجاري الذي تمارسه الشركات الخاصة في السوق. "
        "ويؤثر هذا التمييز على التزامات الجهة القائمة على تشغيل المرفق وعلى حقوق المنتفعين بالخدمة. "
        "كما يجب مراجعة المستندات المنظمة للتشغيل وطبيعة الجهة المختصة قبل اتخاذ أي إجراء قانوني."
    )
    result = reel_pipeline.make_brief("test-key", "test-model", "المرفق العام الاقتصادي", post)
    assert result["generation_mode"] == "deterministic_fallback"
    assert len(result["video_terms"]) == 8


def test_remotion_renderer_resolves_output_path_before_running_from_project_directory():
    source = Path("src/remotion_renderer.py").read_text(encoding="utf-8")
    assert "output_video = output_video.resolve()" in source
    assert "cwd=project_dir" in source


def test_reel_scene_generation_uses_five_distinct_images_and_quota_safe_fallbacks():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    image_generator = Path("src/image_generator.py").read_text(encoding="utf-8")
    assert "reel_scene_count = 5" in source
    assert '1: "pollinations"' in source
    assert '2: "cloudflare"' in source
    assert '3: "gemini"' in source
    assert '4: "openverse"' in source
    assert '5: "pixabay"' in source
    assert '5: "wikimedia"' not in source
    assert "REEL_SCENE_VISUAL_QA_REJECTED" in source
    assert "create_generic_legal_fallback_image" not in source
    assert "LOCAL_SCENE_ILLUSTRATION" not in image_generator


def test_cloudflare_flux2_dev_uses_required_multipart_request_format():
    source = Path("src/image_generator.py").read_text(encoding="utf-8")
    assert "@cf/black-forest-labs/flux-2-dev" in source
    assert "@cf/black-forest-labs/flux-2-klein-9b" in source
    assert "provider_preference == \"cloudflare_klein\"" in source
    assert "files=multipart_fields" in source
    assert "request_fields[\"steps\"]" in source
    assert '"Content-Type": "application/json"' not in source
    assert '"width": str(width)' in source
    assert '"height": str(height)' in source


def test_gemini_image_quota_exhaustion_opens_daily_circuit():
    source = Path("src/image_generator.py").read_text(encoding="utf-8")
    assert "resource_exhausted" in source
    assert 'block_image_provider_for_day("gemini"' in source
    assert "circuit opened for the rest of the Cairo day" in source


def test_reel_scene_budget_is_five_distinct_images_with_pollinations_primary():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    assert "reel_scene_count = 5" in source
    assert "scene_prompts = post_visual_terms(post, visual_topic)[:reel_scene_count]" in source
    assert "brief[\"video_terms\"] = scene_prompts" in source
    assert "if len(scenes) != reel_scene_count" in source
    assert '1: "pollinations"' in source
    assert '2: "cloudflare"' in source
    assert '3: "gemini"' in source
    assert '4: "openverse"' in source
    assert '5: "pixabay"' in source
    assert '5: "wikimedia"' not in source


def test_wikimedia_fallback_is_license_checked_and_attributed():
    source = Path("src/image_generator.py").read_text(encoding="utf-8")
    assert "def _generate_with_wikimedia()" in source
    assert "LicenseShortName" in source
    assert "LicenseUrl" in source
    assert "attribution_required" in source
    assert "WIKIMEDIA_COMMONS_SCENE" in source


def test_gemini_script_topic_drift_falls_back_to_approved_post(monkeypatch):
    from types import SimpleNamespace
    import json

    class FakeModels:
        def generate_content(self, **_kwargs):
            employment_script = (
                "يجب على صاحب العمل مراجعة عقد العمل قبل اتخاذ أي قرار يخص الموظفين. "
                "ويجب توثيق ساعات العمل والراتب والإجازات والجزاءات في سجلات واضحة. "
                "ولا يجوز فصل العامل أو تغيير أجره دون سند قانوني صحيح. "
                "ويحتاج الموظف إلى الاحتفاظ بالمراسلات والمستندات التي تثبت حقوقه. "
                "كما يجب مراجعة اللوائح الداخلية وسياسات الموارد البشرية قبل أي إجراء."
            )
            return SimpleNamespace(text=json.dumps({"script": employment_script, "video_terms": []}, ensure_ascii=False))

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(reel_pipeline.genai, "Client", lambda **_kwargs: FakeClient())
    monkeypatch.delenv("REEL_SKIP_GEMINI", raising=False)
    topic = "المرفق العام الاقتصادي — زاوية جديدة: 3 علامات تحذيرية قبل اتخاذ القرار"
    post = (
        "تخيل أنك تدير منشأة اقتصادية تقدم خدمة حيوية للجمهور، وفجأة وجدت نفسك أمام ضغوط لرفع الأسعار "
        "أو تغيير معايير الخدمة بشكل يمس جوهر التزامك، هنا تظهر طبيعة المرفق العام الاقتصادي ككيان محكوم "
        "بقواعد تختلف عن الشركات التجارية العادية، فالمشرع يضع قيوداً تهدف لضمان استمرارية الخدمة وانتظامها. "
        "وقبل أن تتخذ قراراً قد يضعك في مواجهة قانونية، راقب العلامات الثلاث المتعلقة بالالتزام التعاقدي "
        "والأسعار والمواصفات واستمرارية الخدمة، وراجع السند القانوني الذي يربطك بالجهة الإدارية."
    )
    result = reel_pipeline.make_brief("test-key", "test-model", topic, post)
    assert result["generation_mode"] == "deterministic_fallback"
    assert reel_pipeline._visual_topic_family(result["script"]) == "public_utility"


def test_urlopen_does_not_retry_nontransient_http_429(monkeypatch):
    calls = []
    def rate_limited(request, timeout):
        calls.append((request, timeout))
        raise urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(reel_pipeline.urllib.request, "urlopen", rate_limited)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    try:
        reel_pipeline._urlopen_with_retry(object(), timeout=5, attempts=3)
        assert False, "HTTP 429 must be raised without retries"
    except urllib.error.HTTPError as exc:
        assert exc.code == 429
    assert len(calls) == 1


def test_cloudflare_image_http_429_opens_daily_provider_circuit():
    source = Path("src/image_generator.py").read_text(encoding="utf-8")
    assert "response.status_code == 429 or any(marker in quota_text for marker in quota_markers)" in source
    assert 'block_image_provider_for_day("cloudflare"' in source
    assert "No Cloudflare model will be retried" in source


def test_reel_pipeline_uses_actual_provider_returned_audio_paths():
    source = Path("src/reel_pipeline.py").read_text(encoding="utf-8")
    assert "tts_audio = generate_reel_narration_with_fallbacks(" in source
    assert "fit_reel_narration_duration(tts_audio" in source
    assert "slogan_audio = generate_short_signoff_with_fallbacks(" in source
    assert "slogan_audio=slogan_audio" in source


def test_pinned_reel_recovery_does_not_report_success_when_source_is_ineligible():
    workflow = Path(".github/workflows/reel-regenerate-rejected.yml").read_text(encoding="utf-8")
    assert "PINNED_RECOVERY_SOURCE_NOT_ELIGIBLE" in workflow
    assert "if recovery_source_id:" in workflow
    assert "raise SystemExit(" in workflow


def test_pinned_reel_recovery_logs_safe_eligibility_diagnostics():
    workflow = Path(".github/workflows/reel-regenerate-rejected.yml").read_text(encoding="utf-8")
    assert "PINNED_RECOVERY_SOURCE_DIAGNOSTICS=" in workflow
    assert '"attempt_marker_seen"' in workflow
    assert '"has_external_reel_id"' in workflow


def test_reel_recovery_pin_is_manual_only_not_inherited_by_schedule():
    workflow = Path(".github/workflows/reel-regenerate-rejected.yml").read_text(encoding="utf-8")
    assert "recovery_source_id:" in workflow
    assert "recovery_attempt_id:" in workflow
    assert "REEL_RECOVERY_SOURCE_ID: ${{ inputs.recovery_source_id || '' }}" in workflow
    assert 'REEL_RECOVERY_SOURCE_ID: "20261117-2200-R017"' not in workflow


def test_manual_reel_recovery_prefills_the_known_row15_request():
    workflow = Path(".github/workflows/reel-regenerate-rejected.yml").read_text(encoding="utf-8")
    assert 'default: "20261117-2200-R017"' in workflow
    assert 'default: "row15-public-appointment-textfree-20261119-02"' in workflow
