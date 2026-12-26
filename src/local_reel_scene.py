"""Deterministic, text-free legal scene fallback for Reel production."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw


def render_local_reel_scene(*, topic: str, scene_brief: str, output_path: str, scene_index: int) -> Path:
    """Render an original abstract legal scene without people, public figures, or generated text."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    W, H = 1080, 1920
    navy = (12, 28, 48)
    gold = (190, 151, 76)
    cream = (246, 242, 232)
    ink = (31, 48, 65)
    image = Image.new("RGB", (W, H), navy)
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((54, 54, W-54, H-54), radius=54, fill=cream, outline=gold, width=8)
    d.rounded_rectangle((92, 92, W-92, H-92), radius=42, outline=navy, width=5)
    # A clean editorial desk plane and five distinct evidence/legal objects.
    d.polygon([(95, 1230), (985, 1230), (985, 1780), (95, 1780)], fill=(226, 218, 202))
    variant = (max(1, int(scene_index)) - 1) % 5
    cx, cy = W // 2, 820
    if variant == 0:  # case file / documents
        d.rounded_rectangle((300, 420, 780, 1190), radius=28, fill=(30, 52, 76), outline=gold, width=12)
        d.rounded_rectangle((345, 475, 735, 1135), radius=18, fill=(255, 253, 247), outline=gold, width=5)
        d.rectangle((430, 390, 650, 470), fill=gold)
        for y in (620, 730, 840, 950):
            d.rounded_rectangle((405, y, 670, y+12), radius=6, fill=(120, 132, 142))
        d.ellipse((560, 1010, 660, 1110), outline=gold, width=10)
    elif variant == 1:  # phone / digital evidence
        d.rounded_rectangle((330, 360, 750, 1260), radius=66, fill=ink, outline=gold, width=16)
        d.rounded_rectangle((370, 445, 710, 1160), radius=30, fill=(248, 249, 246))
        d.rounded_rectangle((480, 390, 600, 410), radius=10, fill=gold)
        d.ellipse((505, 1180, 575, 1250), outline=gold, width=8)
        d.rounded_rectangle((425, 590, 655, 830), radius=30, fill=(220, 232, 238), outline=navy, width=8)
        d.line((465, 900, 615, 900), fill=gold, width=12)
        d.line((465, 960, 590, 960), fill=gold, width=12)
    elif variant == 2:  # shield / protection
        points = [(540, 340), (820, 470), (780, 900), (540, 1130), (300, 900), (260, 470)]
        d.polygon(points, fill=(30, 52, 76), outline=gold)
        d.line(points + [points[0]], fill=gold, width=18, joint="curve")
        d.line((400, 730, 500, 840, 690, 620), fill=cream, width=28, joint="curve")
    elif variant == 3:  # balance / legal assessment
        d.rounded_rectangle((510, 390, 570, 1120), radius=20, fill=gold)
        d.ellipse((360, 300, 720, 480), fill=gold, outline=navy, width=8)
        d.line((280, 590, 800, 590), fill=gold, width=20)
        for x in (350, 730):
            d.line((x, 590, x-95, 880), fill=ink, width=12)
            d.line((x, 590, x+95, 880), fill=ink, width=12)
            d.arc((x-150, 800, x+150, 1040), 0, 180, fill=gold, width=18)
        d.rounded_rectangle((390, 1110, 690, 1180), radius=24, fill=ink)
    else:  # calendar / procedural deadline
        d.rounded_rectangle((270, 390, 810, 1190), radius=38, fill=(255, 253, 247), outline=gold, width=18)
        d.rounded_rectangle((270, 390, 810, 560), radius=34, fill=ink)
        for x in (400, 680):
            d.rounded_rectangle((x-18, 340, x+18, 500), radius=16, fill=gold)
        for row in range(3):
            for col in range(3):
                x, y = 390 + col*150, 680 + row*145
                d.rounded_rectangle((x, y, x+82, y+82), radius=14, fill=(224, 218, 205), outline=gold, width=4)
        d.ellipse((565, 870, 745, 1050), outline=gold, width=14)
        d.line((655, 960, 655, 895), fill=ink, width=12)
        d.line((655, 960, 710, 990), fill=ink, width=12)
    # Decorative gold separator; no faces, flags, portraits, leaders, or text.
    d.line((180, 1430, 900, 1430), fill=gold, width=8)
    d.ellipse((510, 1400, 570, 1460), fill=gold)
    image.save(path, format="JPEG", quality=94, optimize=True)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    provenance = {
        "provider": "LOCAL_SCENE_ILLUSTRATION",
        "visual_description": f"Text-free abstract legal evidence illustration for topic: {topic}. Scene: {scene_brief}. Variant: {variant+1}.",
        "topic": str(topic),
        "scene_brief": str(scene_brief),
        "scene_index": int(scene_index),
        "image_sha256": digest,
        "public_figure_exclusion": True,
        "human_subjects": False,
    }
    path.with_suffix(path.suffix + ".provenance.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8"
    )
    return path
