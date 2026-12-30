"""Single source of truth for the Ask Mahmoud professional identity."""
from __future__ import annotations

BRAND_NAME = "اسأل محمود"
PROFESSIONAL_NAME = "محمود خيرت رجب"
PROFESSIONAL_TITLE = "محامٍ ومستشار قانوني في مصر"
BRAND_LOCKUP = f"{BRAND_NAME} | {PROFESSIONAL_NAME}"
BRAND_DESCRIPTOR = "خدمات قانونية للأفراد والشركات"
BRAND_SERVICE_AREA = "متابعة القضايا في القاهرة والجيزة | استشارات أونلاين في جميع محافظات مصر"
BRAND_PROFILE_BIO = (
    "محمود خيرت رجب، محامٍ ومستشار قانوني في مصر. خدمات قانونية للأفراد والشركات "
    "في القضايا المدنية والجنائية والأسرة والعمل والعقود ومنازعات الشركات. "
    "متابعة القضايا بالقاهرة والجيزة واستشارات أونلاين في جميع المحافظات."
)
BRAND_SLOGAN = "خليك فاكر دايما ... اسأل محمود"
BRAND_PRIMARY = (12, 28, 48)       # deep navy
BRAND_ACCENT = (190, 151, 76)     # muted legal gold
BRAND_WHITE = (255, 255, 255)
BRAND_OVERLAY_TEXT = "اسال محمود خيرت - محام ومستشار قانوني"
BRAND_OVERLAY_SUBTEXT = ""
FACEBOOK_BADGE_BLUE = (24, 119, 242)
BLOGGER_BADGE_GREEN = (76, 175, 80)
BRAND_PLATFORM_BADGES = ("facebook", "blogger")


def build_editorial_image_prompt(*, topic: str, post_context: str, visual_description: str) -> str:
    """Constrain generation to a concrete scene grounded in the actual post."""
    topic = " ".join(str(topic or "").split()).strip()
    context = " ".join(str(post_context or "").split()).strip()
    scene = " ".join(str(visual_description or "").split()).strip()
    if not scene:
        raise ValueError("A post-derived visual description is required.")
    # Put the concrete scene first. Downstream image providers may enforce a 2,048
    # character limit; never let broad style rules or long post text truncate the
    # actual subject the image must depict.
    return (
        "PRIMARY VISUAL BRIEF: " + scene[:560] + "\\n"
        + "LEGAL TOPIC: " + (topic[:140] or "Not specified") + "\\n"
        + "Create one photorealistic editorial image. The exact subject and action above must dominate the frame, be immediately recognizable, and use a setting appropriate to the described scene, with realistic contemporary Egyptian settings where relevant. "
        + "Do not replace the scene with a generic lawyer portrait, courthouse, scales, gavel, handshake, generic paperwork, or unrelated office. "
        + "No readable text, letters, numbers, logos, seals, signatures, watermarks, signage, captions, invented legal documents, or invented document writing. "
        + "CAST RULE: Do not depict any woman or girl anywhere, including background, reflections, photographs, posters, silhouettes, crowds, statues, sculptures, figurines, mannequins, or other human-shaped artwork. If a person is essential, depict adult men only. Prefer a people-free scene whenever the legal situation can be communicated clearly without a person; use people only when they are essential to the exact described action. "
        + "STRICT PUBLIC-FIGURE EXCLUSION: Do not depict or imitate any current or former head of state, president, prime minister, monarch, political leader, or senior government official, including portraits, photographs, screens, posters, statues, caricatures, or silhouettes. "
        + "No ancient Egyptian, Pharaonic, fantasy, or historical imagery. "
        + f"SHORT SOURCE CONTEXT: {context[:180] or 'Use only the primary visual brief.'}"
    )
