from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import image_generator
import pytest
from PIL import Image
from io import BytesIO


def _valid_image_bytes():
    buffer = BytesIO()
    Image.new("RGB", (1024, 1024), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class FakeResponse:
    ok = True
    status_code = 200

    def json(self):
        return {}


def test_legal_image_generation_prompt_is_positive_and_post_specific(monkeypatch, tmp_path):
    monkeypatch.setenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", str(tmp_path / "provider-state.json"))
    captured = {}

    def fake_post(url, *, headers, files, timeout):
        captured.update({key: value[1] for key, value in files.items()})
        return FakeResponse()

    monkeypatch.setattr(image_generator.requests, "post", fake_post)
    monkeypatch.setattr(image_generator, "_extract_image_bytes", lambda response: _valid_image_bytes())
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "legal.jpg"
    image_generator.create_legal_image(
        topic="نزاع بشأن مستندات عمل",
        image_brief="A worker reviewing a modern employment document beside a phone at a desk.",
        visual_description="A worker reviewing a modern employment document beside a phone at a desk.",
        post_context="A post about preserving employment records and messages.",
        output_path=str(output),
        cloudflare_account_id="test-account",
        cloudflare_api_token="test-token",
    )

    with Image.open(output) as generated:
        assert generated.size == (1024, 1280)
    assert "negative_prompt" not in captured
    assert captured["width"] == "1024" and captured["height"] == "1280"
    assert captured["steps"] == "25" and captured["guidance"] == "4.5"
    prompt = captured["prompt"]
    assert "A worker reviewing a modern employment document beside a phone at a desk." in prompt
    assert "نزاع بشأن مستندات عمل" in prompt
    assert "preserving employment records and messages" in prompt
    assert "generic lawyer portrait" in prompt
    assert "setting appropriate to the described scene" in prompt
    assert "exact subject and action" in prompt
    assert "invented legal documents" in prompt
    assert "COMPOSITION FORMAT: portrait 4:5" in prompt

    import json
    provenance = json.loads((tmp_path / "legal.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["provider"] == "DIRECT_CLOUDFLARE"
    assert provenance["model"] == "@cf/black-forest-labs/flux-2-dev"
    assert provenance["prompt_sha256"]
    assert provenance["image_sha256"]
    assert provenance["qa_decision"] == "PENDING"



def test_reel_image_generation_uses_native_vertical_dimensions(monkeypatch, tmp_path):
    monkeypatch.setenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", str(tmp_path / "provider-state.json"))
    captured = {}

    def fake_post(url, *, headers, files, timeout):
        captured.update({key: value[1] for key, value in files.items()})
        return FakeResponse()

    monkeypatch.setattr(image_generator.requests, "post", fake_post)
    monkeypatch.setattr(image_generator, "_extract_image_bytes", lambda response: _valid_image_bytes())
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "reel-scene.jpg"
    image_generator.create_legal_image(
        topic="إثبات ساعات العمل",
        image_brief="A close-up of dated work records beside a phone.",
        visual_description="A close-up of dated work records beside a phone.",
        post_context="The post explains how to preserve work records.",
        output_path=str(output),
        cloudflare_account_id="test-account",
        cloudflare_api_token="test-token",
        aspect_ratio="9:16",
    )
    with Image.open(output) as generated:
        assert generated.size == (576, 1024)
    assert "COMPOSITION FORMAT: portrait 9:16" in captured["prompt"]
    import json
    provenance = json.loads((tmp_path / "reel-scene.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["aspect_ratio"] == "9:16"


def test_flux2_klein_provider_uses_fixed_step_multipart_contract(monkeypatch, tmp_path):
    monkeypatch.setenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", str(tmp_path / "provider-state.json"))
    captured = {}

    def fake_post(url, *, headers, files, timeout):
        captured["url"] = url
        captured.update({key: value[1] for key, value in files.items()})
        return FakeResponse()

    monkeypatch.setattr(image_generator.requests, "post", fake_post)
    monkeypatch.setattr(image_generator, "_extract_image_bytes", lambda response: _valid_image_bytes())
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "klein.jpg"
    image_generator.create_legal_image(
        topic="المرفق العام الاقتصادي",
        image_brief="A modern municipal water treatment plant with tanks and pipes.",
        visual_description="A modern municipal water treatment plant with tanks and pipes.",
        post_context="The public utility provides water services.",
        output_path=str(output),
        cloudflare_account_id="test-account",
        cloudflare_api_token="test-token",
        aspect_ratio="9:16",
        provider="cloudflare_klein",
    )

    assert captured["url"].endswith("/@cf/black-forest-labs/flux-2-klein-9b")
    assert captured["width"] == "576" and captured["height"] == "1024"
    assert "steps" not in captured
    import json
    provenance = json.loads((tmp_path / "klein.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["provider"] == "DIRECT_CLOUDFLARE_KLEIN"
    assert provenance["model"] == "@cf/black-forest-labs/flux-2-klein-9b"


def test_wikimedia_scene_fallback_preserves_license_and_attribution(monkeypatch, tmp_path):
    calls = []

    class SearchResponse(FakeResponse):
        def json(self):
            return {
                "query": {
                    "pages": {
                        "123": {
                            "title": "File:Water treatment plant.jpg",
                            "imageinfo": [{
                                "thumburl": "https://upload.wikimedia.org/example-thumb.jpg",
                                "url": "https://upload.wikimedia.org/example-full.jpg",
                                "mime": "image/jpeg",
                                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Water_treatment_plant.jpg",
                                "extmetadata": {
                                    "LicenseShortName": {"value": "CC BY 4.0"},
                                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
                                    "Artist": {"value": "<a href='https://example.com'>Example Photographer</a>"},
                                },
                            }],
                        }
                    }
                }
            }

    class ImageResponse(FakeResponse):
        content = _valid_image_bytes()
        headers = {"content-type": "image/jpeg"}

    def fake_get(url, **kwargs):
        calls.append(url)
        return SearchResponse() if "commons.wikimedia.org/w/api.php" in url else ImageResponse()

    monkeypatch.setattr(image_generator.requests, "get", fake_get)
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "commons.jpg"
    image_generator.create_legal_image(
        topic="المرفق العام الاقتصادي",
        image_brief="A modern municipal water treatment plant with tanks and pipes.",
        visual_description="A modern municipal water treatment plant with tanks and pipes.",
        post_context="The public utility provides water services.",
        output_path=str(output),
        aspect_ratio="9:16",
        provider="wikimedia",
    )

    import json
    provenance = json.loads((tmp_path / "commons.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["provider"] == "WIKIMEDIA_COMMONS_SCENE"
    assert provenance["source_metadata"]["license"] == "CC BY 4.0"
    assert provenance["source_metadata"]["artist"] == "Example Photographer"
    assert provenance["source_metadata"]["attribution_required"] == "true"
    assert len(calls) == 2


def test_openverse_scene_fallback_preserves_cc_by_attribution(monkeypatch, tmp_path):
    import json
    import free_media

    def fake_fetch_openverse_images(terms, output_dir, per_term=5):
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        asset = output_dir / "openverse-water-treatment.png"
        asset.write_bytes(_valid_image_bytes())
        sources = [{
            "file": str(asset),
            "title": "Water treatment plant",
            "description": "Municipal water treatment facility with filtration tanks.",
            "tags": ["water", "treatment", "plant", "municipal"],
            "creator": "Example Openverse Photographer",
            "license": "by",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "source": "flickr",
            "source_url": "https://example.org/source-page",
            "media_url": "https://example.org/media.jpg",
        }]
        (output_dir / "sources.json").write_text(json.dumps(sources), encoding="utf-8")
        return [asset]

    monkeypatch.setattr(free_media, "fetch_openverse_images", fake_fetch_openverse_images)
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "openverse.jpg"
    image_generator.create_legal_image(
        topic="المرفق العام الاقتصادي",
        image_brief="A modern municipal water treatment plant with tanks and pipes.",
        visual_description="A modern municipal water treatment plant with tanks and pipes.",
        post_context="The public utility provides water services.",
        output_path=str(output),
        aspect_ratio="9:16",
        provider="openverse",
    )

    provenance = json.loads((tmp_path / "openverse.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["provider"] == "OPENVERSE_SCENE_STOCK"
    assert provenance["model"] == "openverse-scene-search"
    assert provenance["source_metadata"]["source"] == "Openverse"
    assert provenance["source_metadata"]["license"] == "CC BY"
    assert provenance["source_metadata"]["artist"] == "Example Openverse Photographer"
    assert provenance["source_metadata"]["attribution_required"] == "true"


def test_image_regeneration_brief_preserves_people_actions_and_required_props():
    original = (
        "A clerk and two business partners reviewing a criminal case checklist "
        "at a modern legal office desk with a case file, pen and signed statement."
    )
    regenerated = image_generator.build_image_regeneration_brief(
        original,
        "Make the checklist and case file more prominent; remove unrelated objects.",
    )
    assert original in regenerated
    assert "A clerk and two business partners" in regenerated
    assert "every required subject, person, action" in regenerated.lower()
    assert "Avoid people and hands" not in regenerated
    assert "do not replace the scene with a still life" in regenerated.lower()


def test_image_regeneration_brief_requires_the_original_scene():
    import pytest
    with pytest.raises(ValueError, match="original visual brief"):
        image_generator.build_image_regeneration_brief("", "Fix the scene.")



def test_each_post_gets_a_distinct_row_specific_composition_prompt(monkeypatch, tmp_path):
    monkeypatch.setenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", str(tmp_path / "provider-state.json"))
    prompts = []

    def fake_post(url, *, headers, files, timeout):
        prompts.append(files["prompt"][1])
        return FakeResponse()

    monkeypatch.setattr(image_generator.requests, "post", fake_post)
    monkeypatch.setattr(image_generator, "_extract_image_bytes", lambda response: _valid_image_bytes())
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    common = {
        "topic": "القرارات الإدارية",
        "image_brief": "A company manager reviewing an official administrative decision at a desk.",
        "visual_description": "A company manager reviewing an official administrative decision at a desk.",
        "post_context": "A legal post explaining how to challenge an administrative decision.",
        "cloudflare_account_id": "test-account",
        "cloudflare_api_token": "test-token",
    }
    image_generator.create_legal_image(output_path=str(tmp_path / "row-101.jpg"), **common)
    image_generator.create_legal_image(output_path=str(tmp_path / "row-102.jpg"), **common)

    assert len(prompts) == 2
    assert prompts[0] != prompts[1]
    assert "POST-SPECIFIC VISUAL VARIATION" in prompts[0]
    assert "POST-SPECIFIC VISUAL VARIATION" in prompts[1]
    assert "VISUAL ID:" in prompts[0]
    assert "VISUAL ID:" in prompts[1]



def test_local_scene_provider_is_rejected_to_prevent_placeholder_art(monkeypatch, tmp_path):
    import pytest

    output = tmp_path / "identity-impersonation.jpg"
    with pytest.raises(image_generator.ImageGenerationError, match="Unsupported image provider preference"):
        image_generator.create_legal_image(
            topic="انتحال الشخصية",
            image_brief="Identity verification scene with no text.",
            visual_description="Identity verification scene with no text.",
            post_context="انتحال الشخصية وإجراءات التحقق من الهوية",
            output_path=str(output),
            provider="local_scene",
        )
    assert not output.exists()



def test_duplicate_post_image_guard_rejects_same_visual(tmp_path):
    import pytest

    reference_dir = tmp_path / "generated"
    reference_dir.mkdir()
    first = reference_dir / "old-post.jpg"
    current = reference_dir / "new-post.jpg"

    image = Image.effect_noise((640, 800), 80).convert("RGB")
    image.save(first, format="JPEG", quality=94)
    image.save(current, format="JPEG", quality=94)

    with pytest.raises(image_generator.ImageGenerationError, match="DUPLICATE_POST_IMAGE_BLOCKED"):
        image_generator.assert_image_not_duplicate(str(current), reference_dir=str(reference_dir))


def test_duplicate_post_image_guard_allows_different_visual(tmp_path):
    reference_dir = tmp_path / "generated"
    reference_dir.mkdir()
    first = reference_dir / "old-post.jpg"
    current = reference_dir / "new-post.jpg"

    Image.effect_noise((640, 800), 20).convert("RGB").save(first, format="JPEG", quality=94)
    Image.effect_noise((640, 800), 110).convert("RGB").save(current, format="JPEG", quality=94)

    image_generator.assert_image_not_duplicate(str(current), reference_dir=str(reference_dir))


def test_duplicate_guard_returns_hash_without_reference_directory(tmp_path):
    image_path = tmp_path / "new.jpg"
    Image.effect_noise((640, 800), 75).convert("RGB").save(image_path, format="JPEG", quality=94)
    result = image_generator.assert_image_not_duplicate(
        str(image_path), reference_dir=str(tmp_path / "not-created")
    )
    import hashlib
    assert result == hashlib.sha256(image_path.read_bytes()).hexdigest()


def test_duplicate_guard_rejects_hash_from_persistent_registry(tmp_path):
    image_path = tmp_path / "new.jpg"
    Image.effect_noise((640, 800), 75).convert("RGB").save(image_path, format="JPEG", quality=94)
    import hashlib
    digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
    with pytest.raises(image_generator.ImageGenerationError, match="DUPLICATE_POST_IMAGE_BLOCKED"):
        image_generator.assert_image_not_duplicate(
            str(image_path), reference_dir=str(tmp_path / "empty"), known_hashes={digest}
        )



def test_pixabay_query_uses_scene_nouns_not_camera_direction():
    query, fallback = image_generator._pixabay_scene_queries(
        "امتناع الإدارة عن اتخاذ القرار",
        (
            "A mid-shot of a neutral-looking adult seated at a modern office desk, "
            "hands resting on an open folder, request form, law-book, clipboard, checklist, "
            "wall clock and calendar."
        ),
    )
    assert "government" in query
    assert "office" in query
    assert "paperwork" in query
    assert "documents" in query
    assert "mid" not in query and "shot" not in query and "neutral" not in query
    assert fallback == "office paperwork documents folder"


def test_pixabay_selects_only_metadata_matched_image_and_records_provenance(monkeypatch, tmp_path):
    import json

    monkeypatch.setenv("PIXABAY_API_KEY", "test-pixabay-key")
    monkeypatch.setenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", str(tmp_path / "provider-state.json"))
    calls = []

    class SearchResponse(FakeResponse):
        def json(self):
            return {
                "hits": [
                    {
                        "id": 11,
                        "tags": "beach, sea, summer, travel",
                        "largeImageURL": "https://images.example/irrelevant.jpg",
                        "pageURL": "https://pixabay.com/photos/irrelevant-11/",
                        "user": "irrelevant-user",
                    },
                    {
                        "id": 22,
                        "tags": "office, paperwork, documents, folder, desk",
                        "largeImageURL": "https://images.example/office-documents.jpg",
                        "pageURL": "https://pixabay.com/photos/office-documents-22/",
                        "user": "editorial-user",
                    },
                ]
            }

    class ImageResponse(FakeResponse):
        content = _valid_image_bytes()
        headers = {"content-type": "image/jpeg"}

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return SearchResponse() if url == "https://pixabay.com/api/" else ImageResponse()

    monkeypatch.setattr(image_generator.requests, "get", fake_get)
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "pixabay-scene.jpg"
    image_generator.create_legal_image(
        topic="امتناع الإدارة عن اتخاذ القرار",
        image_brief="An administrative office desk with paperwork and a file.",
        visual_description="An adult seated at an office desk with an open folder, paperwork and documents.",
        post_context="The post explains an administration's refusal to take a legally required decision.",
        output_path=str(output),
        aspect_ratio="9:16",
        provider="pixabay",
    )

    provenance = json.loads((tmp_path / "pixabay-scene.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["provider"] == "PIXABAY_SCENE_STOCK"
    assert provenance["source_metadata"]["image_id"] == "22"
    assert provenance["source_metadata"]["source_page"] == "https://pixabay.com/photos/office-documents-22/"
    assert provenance["source_metadata"]["search_query"] == "government office paperwork documents desk folder"
    assert len(calls) == 3
    assert calls[1][1]["params"]["q"] == provenance["source_metadata"]["search_query"]
    assert calls[2][0] == "https://images.example/office-documents.jpg"


def test_auto_mode_skips_pollinations_without_key_and_uses_open_license_fallback(monkeypatch, tmp_path):
    import json
    import free_media

    monkeypatch.setenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", str(tmp_path / "provider-state.json"))
    monkeypatch.delenv("POLLINATIONS_API_KEY", raising=False)
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    monkeypatch.setattr(
        image_generator,
        "is_image_provider_blocked",
        lambda provider: provider in {"cloudflare", "gemini"},
    )

    def no_openverse_match(terms, output_dir, per_term=5):
        return []

    monkeypatch.setattr(free_media, "fetch_openverse_images", no_openverse_match)

    class WikimediaResponse(FakeResponse):
        def json(self):
            return {
                "query": {"pages": {"123": {"title": "File:Water treatment plant.jpg", "imageinfo": [{
                    "thumburl": "https://upload.wikimedia.org/example-thumb.jpg",
                    "url": "https://upload.wikimedia.org/example-full.jpg",
                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Water_treatment_plant.jpg",
                    "extmetadata": {
                        "LicenseShortName": {"value": "Public domain"},
                        "LicenseUrl": {"value": "https://creativecommons.org/publicdomain/zero/1.0/"},
                        "Artist": {"value": "Public domain"},
                    },
                }]}}}
            }

    class ImageResponse(FakeResponse):
        content = _valid_image_bytes()
        headers = {"content-type": "image/jpeg"}

    def fake_get(url, **kwargs):
        if "commons.wikimedia.org/w/api.php" in url:
            return WikimediaResponse()
        return ImageResponse()

    monkeypatch.setattr(image_generator.requests, "get", fake_get)
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "auto-fallback.jpg"
    image_generator.create_legal_image(
        topic="المرفق العام الاقتصادي",
        image_brief="A modern municipal water treatment plant with tanks and pipes.",
        visual_description="A modern municipal water treatment plant with tanks and pipes.",
        post_context="The post explains a public water utility.",
        output_path=str(output),
        provider="auto",
    )

    provenance = json.loads((tmp_path / "auto-fallback.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["provider"] == "WIKIMEDIA_COMMONS_SCENE"
    assert provenance["source_metadata"]["license"] == "Public domain"

def test_stock_scene_search_query_uses_topic_terms_and_removes_generic_prompt_boilerplate():
    query = image_generator._stock_scene_search_query(
        "بطلان الاستجواب في القانون المصري",
        "Unique article-specific editorial photograph. Scene: التحقيق والاعتراف",
        "A realistic contemporary scene showing this specific situation: التحقيق والاعتراف",
        "بطلان الاستجواب والتحقيق الجنائي والاعتراف",
    )
    assert "lawyer interview room" in query
    assert "written statement" in query
    assert "police interview" not in query
    assert "specific" not in query
    assert "situation" not in query
    assert "contemporary" not in query


def test_stock_scene_search_query_translates_public_employee_termination_topic():
    query = image_generator._stock_scene_search_query(
        "أسباب إنهاء خدمة الموظف العام",
        "A public employee reviewing an official notice.",
        "A public employee reviewing an official notice at a government office.",
        "قرار إنهاء الخدمة والموظف العام",
    )
    assert "government office personnel file" in query
    assert "employment records" in query

def test_stock_scene_search_query_maps_cyber_extortion_to_specific_visual_terms():
    query = image_generator._stock_scene_search_query(
        "الابتزاز الإلكتروني",
        "A close-up smartphone receiving a threatening private message.",
        "Smartphone with a private threatening message; the screen content is blurred.",
        "The post explains cyber extortion and preserving digital evidence.",
    )
    assert "cyber extortion" in query
    assert "online blackmail" in query
    assert "threatening message" in query
    assert "smartphone" in query
    assert len(query) <= 95

def test_stock_scene_query_does_not_misread_arabic_process_as_employment():
    query = image_generator._stock_scene_search_query(
        "الابتزاز الإلكتروني — زاوية جديدة: Checklist عملية قبل بدء أي إجراء",
        "A close-up smartphone receiving an anonymous blackmail threat.",
        "A smartphone with a blurred anonymous threatening message.",
        "الابتزاز الإلكتروني وحفظ الأدلة الرقمية قبل اتخاذ أي إجراء.",
    )
    assert "cyber extortion" in query
    assert "workplace employment" not in query




def test_pixabay_queries_for_interrogation_use_legal_interview_scene_not_crime_scene():
    query, fallback = image_generator._pixabay_scene_queries(
        "بطلان الاستجواب",
        "A lawyer reviewing a written interrogation record in a quiet legal office."
    )
    assert "lawyer" in query
    assert "interview" in query
    assert "documents" in query
    assert fallback == "lawyer office interview legal documents"
    stock_query = image_generator._stock_scene_search_query(
        "بطلان الاستجواب",
        "A lawyer reviewing a written interrogation record in a quiet legal office.",
        "A lawyer reviewing a written interrogation record in a quiet legal office.",
        "التحقيق وحق الدفاع"
    )
    assert "lawyer interview room" in stock_query
    assert "criminal investigation" not in stock_query
    assert "police interview" not in stock_query


def test_pixabay_queries_for_public_employee_dismissal_use_personnel_file_scene():
    query, fallback = image_generator._pixabay_scene_queries(
        "إنهاء خدمة الموظف العام",
        "An official employment termination letter beside a personnel file in a government office."
    )
    assert "government" in query
    assert "personnel" in query
    assert "file" in query
    assert fallback == "government office personnel file employment documents"
    stock_query = image_generator._stock_scene_search_query(
        "إنهاء خدمة الموظف العام",
        "An official employment termination letter beside a personnel file in a government office.",
        "An official employment termination letter beside a personnel file in a government office.",
        "إنهاء خدمة الموظف العام وملف الخدمة"
    )
    assert "government office personnel file" in stock_query
    assert "criminal investigation" not in stock_query



def test_pollinations_insufficient_balance_opens_daily_circuit(monkeypatch, tmp_path):
    monkeypatch.setenv("POLLINATIONS_API_KEY", "test-key")
    monkeypatch.setenv("KHYRAT_IMAGE_PROVIDER_STATE_PATH", str(tmp_path / "provider-state.json"))

    class InsufficientBalanceResponse:
        ok = False
        status_code = 402
        text = '{"code":"INSUFFICIENT_BALANCE","message":"top up to continue"}'
        headers = {"content-type": "application/json"}

    monkeypatch.setattr(image_generator.requests, "get", lambda *args, **kwargs: InsufficientBalanceResponse())
    with pytest.raises(image_generator.ImageGenerationError, match="HTTP 402"):
        image_generator.create_legal_image(
            topic="بطلان الاستجواب",
            image_brief="A lawyer reviewing an interview record in a legal office.",
            visual_description="A lawyer reviewing an interview record in a legal office.",
            post_context="التحقيق وحق الدفاع",
            output_path=str(tmp_path / "pollinations-low-balance.jpg"),
            provider="pollinations",
        )
    assert image_generator.is_image_provider_blocked("pollinations")



def test_pixabay_cast_policy_rejects_women_and_female_coded_statues():
    assert image_generator._pixabay_tags_violate_cast_policy(
        "law justice lady justice statue bronze scales"
    )
    assert image_generator._pixabay_tags_violate_cast_policy(
        "woman portrait legal office"
    )
    assert not image_generator._pixabay_tags_violate_cast_policy(
        "lawyer interview room written statement legal record"
    )


def test_editorial_prompt_excludes_women_and_prefers_people_free_scenes():
    from brand_identity import build_editorial_image_prompt
    prompt = build_editorial_image_prompt(
        topic="إنهاء خدمة الموظف العام",
        post_context="شرح قانوني لإجراءات إنهاء الخدمة.",
        visual_description="A public employee reviewing an official notice in an office.",
    )
    assert "Do not depict any woman or girl" in prompt
    assert "adult men only" in prompt
    assert "Prefer a people-free scene" in prompt
    assert "statues, sculptures, figurines, mannequins" in prompt



def test_openverse_selection_skips_already_published_exact_image(monkeypatch, tmp_path):
    import hashlib

    duplicate_path = tmp_path / "published-copy.png"
    unique_path = tmp_path / "new-scene.png"
    duplicate_path.write_bytes(_valid_image_bytes())
    unique_buffer = BytesIO()
    Image.new("RGB", (1024, 1024), "black").save(unique_buffer, format="PNG")
    unique_path.write_bytes(unique_buffer.getvalue())

    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)
    known = {image_generator._published_image_fingerprint(duplicate_path.read_bytes(), 576, 1024)}
    selected_score, selected_path, _metadata = image_generator._select_nonduplicate_image_candidate(
        [(100, duplicate_path, {"title": "popular duplicate"}), (80, unique_path, {"title": "new scene"})],
        known, 576, 1024,
    )
    assert selected_score == 80
    assert selected_path == unique_path


def test_openverse_selection_fails_closed_when_every_candidate_is_duplicate(monkeypatch, tmp_path):
    import hashlib

    duplicate_path = tmp_path / "published-copy.png"
    duplicate_path.write_bytes(_valid_image_bytes())
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)
    known = {image_generator._published_image_fingerprint(duplicate_path.read_bytes(), 576, 1024)}

    with pytest.raises(image_generator.ImageGenerationError, match="NO_UNIQUE_SCENE_IMAGE"):
        image_generator._select_nonduplicate_image_candidate(
            [(100, duplicate_path, {"title": "duplicate"})],
            known, 576, 1024,
        )



def test_pixabay_skips_previously_published_exact_image_and_uses_next_match(monkeypatch, tmp_path):
    import hashlib
    import json

    monkeypatch.setenv("PIXABAY_API_KEY", "test-key")
    duplicate_bytes = _valid_image_bytes()
    unique_buffer = BytesIO()
    Image.new("RGB", (1024, 1024), "black").save(unique_buffer, format="PNG")
    unique_bytes = unique_buffer.getvalue()
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)
    known_hashes = {image_generator._published_image_fingerprint(duplicate_bytes, 576, 1024)}
    calls = []

    class SearchResponse(FakeResponse):
        def json(self):
            return {
                "hits": [
                    {
                        "id": 1,
                        "tags": "water treatment plant municipal tanks",
                        "largeImageURL": "https://example.test/duplicate.jpg",
                        "pageURL": "https://pixabay.com/photos/duplicate",
                        "user": "First Artist",
                    },
                    {
                        "id": 2,
                        "tags": "water treatment plant municipal filtration",
                        "largeImageURL": "https://example.test/unique.jpg",
                        "pageURL": "https://pixabay.com/photos/unique",
                        "user": "Second Artist",
                    },
                ]
            }

    class ImageResponse(FakeResponse):
        headers = {"content-type": "image/jpeg"}

        def __init__(self, content):
            self.content = content

    def fake_get(url, **kwargs):
        calls.append(url)
        if url == "https://pixabay.com/api/":
            return SearchResponse()
        if url.endswith("/duplicate.jpg"):
            return ImageResponse(duplicate_bytes)
        if url.endswith("/unique.jpg"):
            return ImageResponse(unique_bytes)
        raise AssertionError(f"Unexpected Pixabay URL: {url}")

    monkeypatch.setattr(image_generator.requests, "get", fake_get)
    monkeypatch.setattr(image_generator, "brand_published_image", lambda path: path)

    output = tmp_path / "pixabay-unique.jpg"
    image_generator.create_legal_image(
        topic="المرفق العام الاقتصادي",
        image_brief="A modern municipal water treatment plant with filtration tanks.",
        visual_description="A modern municipal water treatment plant with filtration tanks.",
        post_context="The post explains municipal water treatment facilities.",
        output_path=str(output),
        aspect_ratio="9:16",
        provider="pixabay",
        known_image_hashes=known_hashes,
    )

    provenance = json.loads((tmp_path / "pixabay-unique.jpg.provenance.json").read_text(encoding="utf-8"))
    assert provenance["source_metadata"]["image_id"] == "2"
    assert "https://example.test/duplicate.jpg" in calls
    assert "https://example.test/unique.jpg" in calls
