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



def test_exact_duplicate_cleanup_backs_up_and_verifies_draft_transition(monkeypatch, tmp_path):
    import json
    import deduplicate_blogger_articles as dedupe

    body = "<article><p>" + ("محتوى قانوني متطابق ومفصل يشرح القاعدة والإجراءات والضوابط المصرية. " * 12) + "</p></article>"
    items = [
        {"id": "100", "title": "عنوان قانوني موحد للمقالة الأولى", "content": body, "published": "2026-01-01", "url": "https://example.test/old"},
        {"id": "200", "title": "عنوان قانوني موحد للمقالة الثانية", "content": body, "published": "2026-01-02", "url": "https://example.test/new"},
    ]

    class Request:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    class Posts:
        def __init__(self):
            self.status = {"100": "LIVE", "200": "LIVE"}

        def list(self, **kwargs):
            return Request({"items": [dict(item, status=self.status[item["id"]]) for item in items if self.status[item["id"]] == "LIVE"]})

        def get(self, **kwargs):
            post_id = str(kwargs["postId"])
            item = next(item for item in items if item["id"] == post_id)
            return Request(dict(item, status=self.status[post_id]))

        def revert(self, **kwargs):
            self.status[str(kwargs["postId"])] = "DRAFT"
            return Request({})

    class Service:
        def __init__(self):
            self._posts = Posts()

        def posts(self):
            return self._posts

    service = Service()
    monkeypatch.setattr(dedupe, "service", lambda: service)
    monkeypatch.setattr(dedupe, "blog_id", lambda *_args: "blog")
    monkeypatch.setenv("BLOGGER_DEDUPE_BACKUP_DIR", str(tmp_path / "backups"))

    assert dedupe.main() == 0
    live_ids = [post_id for post_id, status in service.posts().status.items() if status == "LIVE"]
    draft_ids = [post_id for post_id, status in service.posts().status.items() if status == "DRAFT"]
    assert len(live_ids) == 1
    assert len(draft_ids) == 1
    backup = tmp_path / "backups" / f"post-{draft_ids[0]}.json"
    assert backup.is_file()
    saved = json.loads(backup.read_text(encoding="utf-8"))
    assert saved["original_content"] == body
    assert saved["canonical_id"] == live_ids[0]
