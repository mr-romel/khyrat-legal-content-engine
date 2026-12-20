import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from blogger_worker import dedupe_blogger_topics


class _Call:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class _Posts:
    def __init__(self, items):
        self.items = items
        self.reverted = []
        self.deleted = []

    def list(self, **kwargs):
        return _Call({"items": self.items})

    def revert(self, **kwargs):
        self.reverted.append(kwargs["postId"])
        return _Call({})

    def delete(self, **kwargs):
        self.deleted.append(kwargs["postId"])
        return _Call({})


class _Service:
    def __init__(self, items):
        self._posts = _Posts(items)

    def posts(self):
        return self._posts


def test_same_title_with_different_article_body_is_preserved():
    svc = _Service([
        {"id": "1", "title": "عنوان قانوني واحد", "content": "<p>محتوى قانوني مختلف تماماً عن المقال الآخر.</p>", "published": "2026-01-01"},
        {"id": "2", "title": "عنوان قانوني واحد", "content": "<p>شرح قانوني مستقل يتناول مسألة مختلفة.</p>", "published": "2026-01-02"},
    ])
    assert dedupe_blogger_topics(svc, "blog", []) == 0
    assert svc.posts().reverted == []
    assert svc.posts().deleted == []


def test_same_title_and_same_body_moves_newer_copy_to_draft():
    body = "<article><p>نص قانوني متطابق يشرح الشروط والإجراءات والمستندات المطلوبة.</p></article>"
    svc = _Service([
        {"id": "old", "title": "عنوان قانوني واحد", "content": body, "published": "2026-01-01"},
        {"id": "new", "title": "عنوان قانوني واحد", "content": body, "published": "2026-01-02"},
    ])
    assert dedupe_blogger_topics(svc, "blog", []) == 1
    assert svc.posts().reverted == ["new"]
    assert svc.posts().deleted == []



def test_canonical_body_ignores_html_formatting_and_script_noise():
    from deduplicate_blogger_articles import canonical_body

    first = "<article><p>نص قانوني مهم.</p><script>secret()</script></article>"
    second = "<div><p>نص   قانوني مهم.</p><style>.x{display:none}</style></div>"
    assert canonical_body(first) == canonical_body(second)
