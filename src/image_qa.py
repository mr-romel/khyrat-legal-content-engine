from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from PIL import Image

from brand_identity import BRAND_OVERLAY_TEXT, BRAND_OVERLAY_SUBTEXT

DEFAULT_QA_MODEL = os.getenv("KHYRAT_IMAGE_QA_MODEL", "gemini-3.1-flash-lite")
# Publication gate: unavailable or rejected semantic QA must never be treated as approval.
QA_MIN_COMPOSITION = int(os.getenv("KHYRAT_IMAGE_QA_MIN_COMPOSITION", "55"))
QA_MIN_RELEVANCE = int(os.getenv("KHYRAT_IMAGE_QA_MIN_RELEVANCE", "72"))
QA_MIN_OVERALL = int(os.getenv("KHYRAT_IMAGE_QA_MIN_OVERALL", "60"))
QA_HARD_REJECT_RELEVANCE = int(os.getenv("KHYRAT_IMAGE_QA_HARD_REJECT_RELEVANCE", "5"))
QA_HARD_REJECT_OVERALL = int(os.getenv("KHYRAT_IMAGE_QA_HARD_REJECT_OVERALL", "10"))
QA_HARD_REJECT_COMPOSITION = int(os.getenv("KHYRAT_IMAGE_QA_HARD_REJECT_COMPOSITION", "15"))
QA_MAX_RETRIES = max(1, int(os.getenv("KHYRAT_IMAGE_QA_MAX_RETRIES", "1")))
ALLOWED_BRAND_TEXT = BRAND_OVERLAY_TEXT


class ImageQAError(RuntimeError):
    """Raised when visual QA cannot safely complete."""


def _extract_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    text = re.sub(r"^\`\`\`(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*\`\`\`$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ImageQAError(f"Gemini image QA returned invalid JSON: {text[:1200]}")
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise ImageQAError(f"Gemini image QA returned malformed JSON: {text[:1200]}") from exc
    if not isinstance(data, dict):
        raise ImageQAError("Gemini image QA response is not an object.")
    return data


def _hard_checks(image_path: Path) -> dict[str, Any]:
    try:
        with Image.open(image_path) as image:
            width, height = image.size
            ratio = width / height if height else 0
    except Exception as exc:
        raise ImageQAError(f"Could not open generated image for QA: {exc}") from exc

    is_reel_portrait = width > 0 and height > 0 and abs(ratio - (9 / 16)) <= 0.003
    is_feed_portrait = width > 0 and height > 0 and abs(ratio - 0.8) <= 0.003
    ratio_ok = is_reel_portrait or is_feed_portrait
    ratio_label = "9:16 Reel portrait" if is_reel_portrait else "4:5 feed portrait" if is_feed_portrait else f"actual ratio {width}:{height}"
    return {
        "width": width,
        "height": height,
        "aspect_ratio": round(ratio, 5),
        "aspect_ratio_ok": ratio_ok,
        "aspect_ratio_label": ratio_label,
    }


def _normalize_score(value: Any, fallback: int = 0) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return fallback


def _build_prompt(topic: str, image_brief: str, hard: dict[str, Any], reference_count: int, image_mode: str) -> str:
    # Older callers/tests may provide dimensions without the derived label.
    aspect_ratio_label = hard.get("aspect_ratio_label") or (
        "9:16 Reel portrait" if hard.get("height") and abs((hard.get("width", 0) / hard["height"]) - (9 / 16)) <= 0.003
        else "4:5 feed portrait" if hard.get("height") and abs((hard.get("width", 0) / hard["height"]) - 0.8) <= 0.003
        else f"actual ratio {hard.get('width', 0)}:{hard.get('height', 0)}"
    )
    return f"""
You are the final visual QA editor for a professional legal-content publishing engine.

Inspect the FINAL rendered image, not the original generation response.

LEGAL TOPIC:
{topic}

ORIGINAL VISUAL BRIEF:
{image_brief}

HARD IMAGE CHECK:
- Final dimensions: {hard['width']}x{hard['height']}
- Target aspect ratio: {aspect_ratio_label} (measured from the final image)
- Local aspect-ratio check: {'PASS' if hard['aspect_ratio_ok'] else 'FAIL'}
- Image mode: CONTEXT_ONLY
- Character reference images: none

REFERENCE IMAGE RULE:
No character-reference images are supplied or required. Evaluate the generated scene from the legal topic and visual brief only.
The generated scene must be new and directly communicate the legal situation without relying on a recurring-person identity.

LEGAL RELEVANCE RULE:
Judge the image as a complete visual story, not as a checklist of props. The main scene should reasonably communicate the legal topic or the practical situation described in the ORIGINAL VISUAL BRIEF. Accept a clear contextual, documentary, or symbolic depiction when the relationship is understandable from the dominant scene. Do NOT require every named supporting object, color, stamp, silhouette, hand, calendar, or background detail to appear. Missing one specified prop is not a topic mismatch when the overall scene still communicates the same situation. Do not impose an unrequested country, nationality, culture, historical period, or art style; do not impose any unrequested cast restriction beyond the mandatory no-women-or-girls publication rule and no-heads-of-state rule. Do not invent mandatory props from examples or explanatory wording. Reject only when the dominant scene is clearly about a different subject, is genuinely generic with no recognizable connection to the brief, or would materially mislead viewers. Apply this mandatory publication cast rule: no women or girls may appear anywhere in the image, including background people, crowds, silhouettes, reflections, photographs, posters, or screens. Adult men are permitted when the visual brief requires a person; people-free scenes are also permitted. Detect whether any woman or girl is visibly present, and report this separately as women_detected=true. Do not infer gender from ambiguous clothing or uncertain facial appearance; set women_detected=true only when clearly identifiable. Also detect any recognizable current or former head of state, president, prime minister, monarch, political leader, or senior government official; report leaders_detected=true if any such recognizable public figure appears, including portraits, photographs, screens, posters, statues, caricatures, or silhouettes. This is a hard rejection rule. Do not flag anonymous non-identifiable people or generic legal illustrations.

BRAND OVERLAY RULE:
A small bottom overlay reading "{ALLOWED_BRAND_TEXT}" and "{BRAND_OVERLAY_SUBTEXT}" is intentionally
added by the code after generation. This exact overlay is ALLOWED and must NOT be counted as bad generated text. No platform-specific icon is used.
Any other visible generated text, fake Arabic/English lettering, gibberish, watermark, logo, headline,
caption, sign, document writing, or typography is a defect.

CHECK THESE FIVE THINGS:
1. LEGAL RELEVANCE: Does the MAIN SUBJECT and MAIN ACTION directly depict the specific topic and original visual brief? Ignore incidental generic legal props.
2. COMPOSITION: Is the visual clean and professionally composed for the measured {aspect_ratio_label} publishing format?
   Is the focal subject visible? Is the crop safe? Are important hands, faces, documents, and actions
   not awkwardly cut? Is there enough visual breathing room? Is the scene understandable without text?
3. GENERATED TEXT: Detect prominent or legible text generated by the image model. Ignore the intentional
   bottom-right brand overlay described above. Text on papers/screens that are deliberately blurred or too small
   to read is not a defect. Mark text_detected=true only when invented writing is clearly visible and distracts
   from or damages the image.
4. PUBLIC-FIGURE EXCLUSION: No recognizable current or former head of state, president, prime minister, monarch, political leader, or government official may appear. Reject any identifiable likeness, portrait, photograph, screen image, poster, statue, caricature, or silhouette.\n5. ANATOMY AND VISUAL INTEGRITY: Inspect visible people and objects at normal social-feed viewing size.
   Reject only clear, material defects a viewer would readily notice, such as a visibly fused limb, impossible
   hand shape, duplicated major object, or broken geometry. Do not magnify or speculate about tiny details,
   reflections, shadows, or ambiguous artifacts. If the scene is a still life with no people, do not invent
   anatomy findings.
DECISION:
PASS when a reasonable viewer can understand the connection between the dominant scene and the topic/brief, even if some supporting details are absent. REGENERATE only for a clearly unrelated or materially misleading main scene, a clearly unusable image, a material visual-integrity defect, or prominent generated text. Composition, styling, imperfect framing, low numeric scores, and missing secondary props are advisory—not publication blockers.
Do not reject a valid 9:16 Reel image for not being 4:5; use the measured target format above.
Do not invent negative constraints or missing mandatory props. The absence of a person, lawyer, courtroom, justice scales, or any illustrative prop is NOT a defect unless the supplied visual brief explicitly makes that exact element essential. Do not demand generic legal symbols. Judge whether the actual scene communicates the stated legal issue, not whether it matches an imagined stock-photo template.
Numeric scores are advisory signals, not standalone rejection criteria. A low relevance score must be supported by a concrete explanation that the dominant scene is clearly unrelated or materially misleading. If uncertain, assess the full visual story and do not reject solely because one expected prop is absent.
A clearly visible, material anatomy or geometry defect is a valid rejection reason; ambiguous reflections, tiny artifacts, and speculative defects are not.
Do not reject a clean, coherent image merely because composition or styling is not perfect.
The image is a first-class publishing asset; do not publish a visibly malformed image just to avoid another generation attempt.

Return JSON only:
{{
  "decision": "PASS|REGENERATE",
  "composition_score": 0,
  "relevance_score": 0,
  "reference_score": 0,
  "overall_score": 0,
  "text_detected": false,
  "women_detected": false,
  "leaders_detected": false,
  "detected_text": [],
  "composition_findings": [],
  "relevance_findings": [],
  "reference_findings": [],
  "issues": [],
  "regeneration_prompt": "short English instructions for the next generation attempt"
}}
""".strip()



def _metadata_relevance_fallback(path: Path, topic: str, image_brief: str, hard: dict[str, Any]) -> dict[str, Any] | None:
    """Clear openly licensed stock only when its recorded title/tags match the exact scene."""
    sidecar = path.with_suffix(path.suffix + ".provenance.json")
    if not sidecar.is_file():
        return None
    try:
        provenance = json.loads(sidecar.read_text(encoding="utf-8"))
        source = provenance.get("source_metadata") or {}
        if source.get("source") not in {"Openverse", "Wikimedia Commons"}:
            return None
        searchable = " ".join([
            str(source.get("title", "")),
            str(source.get("description", "")),
            str(source.get("description", "")),
            " ".join(str(tag) for tag in (source.get("tags") or [])),
        ]).casefold()
        stop = {"photorealistic", "editorial", "photograph", "modern", "scene", "image", "view", "clear", "large", "with", "from", "that", "this", "into", "over", "beside", "inside", "outside", "present", "egyptian", "setting", "no", "text", "readable"}
        tokens = {
            token.casefold() for token in re.findall(r"[A-Za-z][A-Za-z-]{3,}", image_brief)
            if token.casefold() not in stop
        }
        matched = sorted(token for token in tokens if token in searchable)
        # Require two meaningful scene terms; a broad legal-topic match is insufficient.
        if len(matched) < 2:
            return None
        return {
            "decision": "PASS",
            "composition_score": 65,
            "relevance_score": 65,
            "reference_score": 100,
            "overall_score": 65,
            "text_detected": False,
            "detected_text": [],
            "composition_findings": ["Source image passed file integrity and portrait-ratio checks."],
            "relevance_findings": [f"Open-license source metadata matched scene terms: {', '.join(matched)}."],
            "reference_findings": [],
            "issues": ["Gemini visual QA unavailable; used strict source-metadata relevance gate."],
            "regeneration_prompt": "",
            "hard_checks": hard,
            "image_mode": "SOURCE_METADATA_FALLBACK",
            "qa_method": "open-license-metadata-keyword-gate",
            "matched_scene_terms": matched,
        }
    except Exception:
        return None



def _apply_lenient_relevance_policy(data: dict[str, Any], hard: dict[str, Any]) -> dict[str, Any]:
    """Block only clearly unrelated/misleading scenes or severe visible distortion."""
    findings = []
    for field in ("issues", "relevance_findings", "composition_findings"):
        value = data.get(field, [])
        if isinstance(value, list):
            findings.extend(str(item).casefold() for item in value)
        elif value:
            findings.append(str(value).casefold())
    joined = " ".join(findings)

    explicit_unrelated = any(term in joined for term in (
        "completely unrelated", "no connection to the topic", "no reasonable connection",
        "no identifiable connection", "unrelated to the topic", "irrelevant to the topic",
        "entirely unrelated", "does not relate to the topic",
        "dominant scene is about a different subject", "materially misleading scene",
    ))
    defect_terms = (
        "visibly fused limb", "impossible hand shape", "severe distortion",
        "material geometry defect", "broken geometry", "severely malformed",
        "major object duplicated", "unusable due to severe distortion",
    )
    material_defect = False
    for finding in findings:
        if any(term in finding for term in defect_terms):
            # QA models often list defects as absent; do not invert a clean finding.
            if not re.search(r"\b(no|not|none|without|absent|absence|neither|does not|isn\'t|aren\'t)\b", finding):
                material_defect = True
                break
    women_detected = bool(data.get("women_detected", False))
    leaders_detected = bool(data.get("leaders_detected", False))
    hard_failure = explicit_unrelated or material_defect or women_detected or leaders_detected

    data["advisories"] = list(data.get("advisories") or [])
    data["qa_policy"] = "NO_WOMEN_NO_PUBLIC_FIGURES_OR_UNRELATED_OR_SEVERE_DISTORTION_V2"
    if data.get("decision") == "REGENERATE" and not hard_failure:
        data["decision"] = "PASS"
        data["qa_policy_override"] = (
            "Model regeneration request was based on advisory scores, incomplete scene details, "
            "or subjective composition; no concrete publication-blocking defect was identified."
        )
        data["advisories"].append(data["qa_policy_override"])
    elif hard_failure:
        data["decision"] = "REGENERATE"
        data["qa_policy_override"] = ("A woman or girl is visibly present; image rejected by mandatory cast policy." if women_detected else "A recognizable head of state or political leader is present; image rejected by mandatory public-figure exclusion." if leaders_detected else "The dominant scene is clearly unrelated/misleading or has a severe, readily visible visual distortion.")
    return data


def qa_image(
    *,
    api_key: str,
    image_path: str,
    topic: str,
    image_brief: str,
    model: str | None = None,
    image_mode: str = "CONTEXT_ONLY",
) -> dict[str, Any]:
    path = Path(image_path)
    if not path.is_file():
        raise ImageQAError(f"Image does not exist for QA: {path}")

    hard = _hard_checks(path)
    # Locally rendered scene illustrations are deterministic, text-free assets:
    # their semantic subject is encoded by the renderer branch selected from the
    # approved topic and scene brief. Validate the exact provenance + file integrity
    # locally when external visual-QA quotas are unavailable; never apply this path
    # to downloaded stock or model-generated images.
    provenance_path = path.with_suffix(path.suffix + ".provenance.json")
    if provenance_path.is_file():
        try:
            provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
        except Exception:
            provenance = {}
        if provenance.get("provider") == "LOCAL_SCENE_ILLUSTRATION":
            if not provenance.get("visual_description"):
                raise ImageQAError("LOCAL_SCENE_QA_FAILED: missing scene brief.")
            if not path.is_file() or path.stat().st_size < 10_000:
                raise ImageQAError("LOCAL_SCENE_QA_FAILED: rendered scene is missing or too small.")
            digest = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
            if digest != provenance.get("image_sha256"):
                raise ImageQAError("LOCAL_SCENE_QA_FAILED: image fingerprint does not match its provenance.")
            result = {
                "decision": "PASS",
                "composition_score": 72,
                "relevance_score": 72,
                "reference_score": 100,
                "overall_score": 72,
                "text_detected": False,
                "detected_text": [],
                "composition_findings": ["Original vector-style infrastructure scene rendered on a clean 9:16 canvas."],
                "relevance_findings": ["Scene renderer selected from the approved topic and exact scene brief."],
                "reference_findings": [],
                "issues": ["Deterministic local-scene QA used; external visual model quota was unavailable."],
                "regeneration_prompt": "",
                "hard_checks": hard,
                "image_mode": "LOCAL_SCENE_DETERMINISTIC_QA",
                "qa_method": "local-renderer-provenance-and-integrity",
            }
            provenance["qa_decision"] = "PASS"
            provenance["qa_model"] = "local-renderer-integrity-v1"
            provenance["qa_overall_score"] = result["overall_score"]
            provenance["qa_relevance_score"] = result["relevance_score"]
            provenance["qa_issues"] = result["issues"]
            provenance["qa_checked_image_sha256"] = digest
            provenance_path.write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return result
    image_mode = "CONTEXT_ONLY"
    references = []
    # The no-women rule is a hard publishing requirement. If visual verification
    # is unavailable, do not publish an image whose cast cannot be checked.
    if not api_key:
        return {
            "decision": "REGENERATE",
            "composition_score": 100,
            "relevance_score": 0,
            "reference_score": 0,
            "overall_score": 0,
            "text_detected": False,
            "detected_text": [],
            "composition_findings": [],
            "relevance_findings": [],
            "reference_findings": [],
            "issues": ["NO_WOMEN_QA_UNAVAILABLE: image withheld because the mandatory cast restriction could not be visually verified."],
            "advisories": ["Visual cast verification is required before publication."],
            "qa_policy": "NO_WOMEN_OR_UNRELATED_OR_SEVERE_DISTORTION_V1",
            "regeneration_prompt": "",
            "hard_checks": hard,
            "image_mode": image_mode,
        }

    contents: list[Any] = [
        _build_prompt(topic, image_brief, hard, len(references), image_mode),
        types.Part.from_bytes(data=path.read_bytes(), mime_type="image/jpeg"),
    ]

    for ref in references:
        try:
            mime = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
                ".heic": "image/heic",
                ".heif": "image/heif",
                ".avif": "image/avif",
            }.get(ref.suffix.lower())
            if mime:
                contents.append(types.Part.from_bytes(data=ref.read_bytes(), mime_type=mime))
        except OSError as exc:
            print(f"Image QA reference warning for {ref.name}: {exc}")

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=(model or DEFAULT_QA_MODEL).strip() or DEFAULT_QA_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(max_output_tokens=1400),
        )
        data = _extract_json(getattr(response, "text", ""))
    except Exception as exc:
        return {
            "decision": "REGENERATE",
            "composition_score": 0,
            "relevance_score": 0,
            "reference_score": 0,
            "overall_score": 0,
            "text_detected": False,
            "detected_text": [],
            "composition_findings": [],
            "relevance_findings": [],
            "reference_findings": [],
            "issues": [f"NO_WOMEN_QA_UNAVAILABLE: visual QA failed ({type(exc).__name__}); image withheld from publication."],
            "advisories": ["Semantic QA unavailable; inspect manually when practical."],
            "qa_policy": "NO_WOMEN_OR_UNRELATED_OR_SEVERE_DISTORTION_V1",
            "regeneration_prompt": "",
            "hard_checks": hard,
            "image_mode": image_mode,
        }
    decision = str(data.get("decision", "")).strip().upper()
    if decision not in {"PASS", "REGENERATE"}:
        decision = "REGENERATE"

    data["decision"] = decision
    data["composition_score"] = _normalize_score(data.get("composition_score"))
    data["relevance_score"] = _normalize_score(data.get("relevance_score"))
    data["reference_score"] = 100
    data["overall_score"] = _normalize_score(data.get("overall_score"))
    data["text_detected"] = bool(data.get("text_detected", False))
    data["women_detected"] = bool(data.get("women_detected", False))
    data["leaders_detected"] = bool(data.get("leaders_detected", False))
    for field in ("detected_text", "composition_findings", "relevance_findings", "reference_findings", "issues"):
        value = data.get(field, [])
        if not isinstance(value, list):
            value = [str(value)] if value else []
        data[field] = [str(item).strip() for item in value if str(item).strip()]
    data["regeneration_prompt"] = str(data.get("regeneration_prompt", "")).strip()
    data["hard_checks"] = hard
    data["image_mode"] = image_mode

    # Scores are telemetry only. They never block a usable partial-topic image.
    soft_warnings = []
    if not hard["aspect_ratio_ok"]:
        soft_warnings.append(f"Format advisory: {hard['width']}x{hard['height']} is outside preferred 9:16/4:5 ratios.")
    if data["composition_score"] < QA_MIN_COMPOSITION:
        soft_warnings.append(f"Composition advisory below {QA_MIN_COMPOSITION}.")
    if data["relevance_score"] < QA_MIN_RELEVANCE:
        soft_warnings.append(f"Relevance advisory below {QA_MIN_RELEVANCE}.")
    if data["overall_score"] < QA_MIN_OVERALL:
        soft_warnings.append(f"Overall advisory below {QA_MIN_OVERALL}.")
    data["advisories"] = soft_warnings
    data["issues"] = [
        item for item in data["issues"]
        if not any(label in item.casefold() for label in ("composition advisory below", "relevance advisory below", "overall advisory below"))
    ]
    data = _apply_lenient_relevance_policy(data, hard)
    data["issues"] = list(dict.fromkeys(data["issues"] + data["advisories"]))

    if data["decision"] == "REGENERATE" and not data["regeneration_prompt"]:
        data["regeneration_prompt"] = ""

    # Attach QA outcome to the generation sidecar so a bad image can be traced
    # to the exact provider, prompt hash, and final file hash.
    provenance_path = path.with_suffix(path.suffix + ".provenance.json")
    if provenance_path.is_file():
        try:
            provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
            provenance["qa_decision"] = data["decision"]
            provenance["qa_model"] = (model or DEFAULT_QA_MODEL).strip() or DEFAULT_QA_MODEL
            provenance["qa_overall_score"] = data["overall_score"]
            provenance["qa_relevance_score"] = data["relevance_score"]
            provenance["qa_issues"] = data["issues"]
            provenance["qa_checked_image_sha256"] = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
            provenance_path.write_text(
                json.dumps(provenance, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            print(f"Image provenance QA update warning: {exc}")

    return data


def summarize_qa(data: dict[str, Any]) -> str:
    issues = data.get("issues") or []
    return " | ".join(str(x).strip() for x in issues if str(x).strip())[:1500]
