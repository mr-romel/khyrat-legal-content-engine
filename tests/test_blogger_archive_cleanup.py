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
