import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from blogger_similarity_audit import (
    compare_posts,
    extract_text,
    normalize_arabic,
    cluster_posts,
)


def test_normalize_arabic_title_unifies_common_variants():
    assert normalize_arabic("أسباب بطلان الاستجواب") == normalize_arabic("اسباب بطلان الاستجواب")


def test_extract_text_ignores_script_and_style():
    text = extract_text("<article><h2>عنوان</h2><p>نص قانوني</p><script>ignore()</script><style>.x{}</style></article>")
    assert "عنوان" in text and "نص قانوني" in text
    assert "ignore" not in text and ".x" not in text


def test_similarity_audit_flags_related_titles_with_overlapping_body():
    left = {
        "title": "ما هو الاختصاص الولائي في القانون المصري؟",
        "content": "<p>الاختصاص الولائي يحدد المحكمة المختصة بنظر النزاع وفق قواعد توزيع الولاية القضائية والإجراءات.</p>",
    }
    right = {
        "title": "الاختصاص الولائي في القانون المصري: كيف تتجنب عدم اختصاص المحكمة؟",
        "content": "<p>الاختصاص الولائي يحدد المحكمة المختصة بنظر النزاع وفق قواعد توزيع الولاية القضائية والإجراءات مع خطوات عملية.</p>",
    }
    left["_text"] = extract_text(left["content"])
    right["_text"] = extract_text(right["content"])
    result = compare_posts(left, right)
    assert result["candidate"] is True
    assert result["title_ratio"] > 0.5


def test_similarity_audit_does_not_merge_unrelated_legal_topics():
    posts = [
        {"title": "بطلان الاستجواب وضمانات المتهم", "content": "<p>الاستجواب وحق الدفاع ومحضر التحقيق.</p>"},
        {"title": "شروط ترخيص البناء في مصر", "content": "<p>اشتراطات البناء والتراخيص والرسوم والجهة الإدارية.</p>"},
    ]
    clusters, pairs = cluster_posts(posts)
    assert clusters == []
    assert pairs == []


def test_similarity_audit_clusters_variants_without_modifying_posts():
    posts = [
        {"id": "1", "title": "الاختصاص الولائي في القانون المصري", "content": "<p>المحكمة المختصة والولاية القضائية وضوابط رفع الدعوى.</p>"},
        {"id": "2", "title": "ما هو الاختصاص الولائي؟", "content": "<p>المحكمة المختصة والولاية القضائية وضوابط رفع الدعوى مع مثال.</p>"},
    ]
    clusters, pairs = cluster_posts(posts)
    assert len(clusters) == 1
    assert len(pairs) == 1
    assert posts[0]["title"] == "الاختصاص الولائي في القانون المصري"
