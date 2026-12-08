import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from blogger_archive_cleanup import _article_plain_text


def test_article_plain_text_decodes_escaped_markup_before_stripping_tags():
    source = (
        "&lt;article class=&quot;khyrat-legal-article&quot; itemscope "
        "itemtype=&quot;https://schema.org/Article&quot;&gt;"
        "&lt;p&gt;الإجابة المختصرة: يجب إثبات الطلب والمستندات.&lt;/p&gt;"
        "&lt;script&gt;window.secret = 'ignore me';&lt;/script&gt;"
        "&lt;style&gt;.hidden { display:none }&lt;/style&gt;"
        "&lt;/article&gt;"
    )
    result = _article_plain_text(source)
    assert "الإجابة المختصرة" in result
    assert "khyrat-legal-article" not in result
    assert "schema.org" not in result
    assert "window.secret" not in result
    assert "display:none" not in result


def test_article_plain_text_handles_normal_html_and_collapses_whitespace():
    source = "<article><h2>عنوان</h2><p>نص <strong>قانوني</strong> واضح</p></article>"
    assert _article_plain_text(source) == "عنوان نص قانوني واضح"


def test_github_raw_image_extractor_only_accepts_image_src_on_raw_host():
    from blogger_archive_cleanup import _github_raw_image_urls

    html = (
        '<img src="https://raw.githubusercontent.com/mr-romel/repo/main/a.jpg" alt="a">'
        '<img src="https://example.com/b.jpg" alt="b">'
        '<a href="https://raw.githubusercontent.com/mr-romel/repo/main/c.jpg">link</a>'
    )
    assert _github_raw_image_urls(html) == [
        "https://raw.githubusercontent.com/mr-romel/repo/main/a.jpg"
    ]


def test_github_raw_image_migration_backups_and_verifies_blogger_rehost(monkeypatch, tmp_path):
    import json
    import blogger_archive_cleanup as migration

    class Response:
        ok = True
        status_code = 200
        url = "https://raw.githubusercontent.com/mr-romel/repo/main/legal.jpg"
        headers = {"content-type": "image/jpeg"}
        content = b"not-used-because-image-decoder-is-mocked"

        def raise_for_status(self):
            return None

    monkeypatch.setattr(migration.requests, "get", lambda *args, **kwargs: Response())
    monkeypatch.setattr(
        migration,
        "_download_github_image_to_file",
        lambda url, directory: (directory / "legal.jpg"),
    )
    def fake_download(url, directory):
        path = directory / "legal.jpg"
        path.write_bytes(b"image-bytes")
        return path
    monkeypatch.setattr(migration, "_download_github_image_to_file", fake_download)
    monkeypatch.setattr(migration, "upload_blogger_image", lambda path: "https://blogger.googleusercontent.com/img/legal.jpg")

    original = '<p>مقال قانوني</p><img src="https://raw.githubusercontent.com/mr-romel/repo/main/legal.jpg" alt="مستند">'
    record = {"id": "123", "title": "عنوان", "url": "https://example.blogspot.com/p.html", "content": original}

    class Request:
        def __init__(self, callback):
            self.callback = callback
        def execute(self):
            return self.callback()

    class Posts:
        def __init__(self):
            self.content = original
        def patch(self, blogId, postId, body):
            return Request(lambda: setattr(self, "content", body["content"]) or {})
        def get(self, blogId, postId):
            return Request(lambda: {"content": self.content})

    class Service:
        def __init__(self):
            self._posts = Posts()
        def posts(self):
            return self._posts

    service = Service()
    result = migration.migrate_github_raw_images(
        [record], service, "blog-id", limit=10, backup_dir=str(tmp_path / "backup")
    )
    assert result["posts_migrated"] == 1
    assert result["images_migrated"] == 1
    assert "raw.githubusercontent.com" not in service.posts().content
    assert "blogger.googleusercontent.com" in service.posts().content
    backup = json.loads((tmp_path / "backup" / "post-123.json").read_text(encoding="utf-8"))
    assert backup["original_content"] == original
