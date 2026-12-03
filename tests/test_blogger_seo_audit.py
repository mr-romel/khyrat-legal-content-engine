from __future__ import annotations

import json

from blogger_seo_audit import norm_title, run


class FakeResponse:
    def __init__(self, url: str, status_code: int, text: str):
        self.url = url
        self.status_code = status_code
        self.text = text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return json.loads(self.text)


def test_norm_title_collapses_arabic_variants():
    assert norm_title("إجراءات تقسيم التركة") == norm_title("اجراءات تقسيم التركة")


def test_run_reports_duplicate_titles_and_does_not_claim_google_crawl(monkeypatch, tmp_path):
    import blogger_seo_audit as audit

    feed = {
        "feed": {
            "entry": [
                {"title": {"$t": "تقسيم التركة"}, "content": {"$t": "<p>" + ("محتوى قانوني " * 80) + "</p>"},
                 "link": [{"rel": "alternate", "href": "https://askmahmoudkhyrat.blogspot.com/2026/10/a.html"}],
                 "published": {"$t": "2026-10-01T10:00:00Z"}, "updated": {"$t": "2026-10-02T10:00:00Z"}},
                {"title": {"$t": "تقسيم التركة"}, "content": {"$t": "<p>" + ("محتوى قانوني " * 80) + "</p>"},
                 "link": [{"rel": "alternate", "href": "https://askmahmoudkhyrat.blogspot.com/2026/10/b.html"}]},
            ]
        }
    }
    sitemap = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://askmahmoudkhyrat.blogspot.com/2026/10/a.html</loc></url></urlset>'

    def fake_get(url, **kwargs):
        if "feeds/posts/default" in url:
            return FakeResponse(url, 200, json.dumps(feed, ensure_ascii=False))
        if "sitemap.xml" in url:
            return FakeResponse(url, 200, sitemap)
        if "robots.txt" in url:
            return FakeResponse(url, 200, "User-agent: *")
        return FakeResponse(url, 200, "<html>ok</html>")

    monkeypatch.setattr(audit.requests, "get", fake_get)
    monkeypatch.setattr(audit.requests, "Session", lambda: type("Session", (), {
        "headers": {},
        "get": staticmethod(fake_get),
    })())
    report = run(str(tmp_path / "audit"))
    assert report["summary"]["posts_in_feed"] == 2
    assert report["summary"]["feed_urls_missing_from_sitemap"] == 1
    assert report["summary"]["posts_without_internal_links"] == 2
    assert any(x["code"] == "FEED_URL_NOT_IN_SITEMAP" for x in report["findings"])
    assert any(x["code"] == "DUPLICATE_TITLE" for x in report["findings"])
    assert "does not measure Googlebot crawl" in report["important_limit"]
    assert (tmp_path / "audit" / "report.md").exists()

# Audit trigger: verify live Blogger canonical/feed/sitemap health after URL repairs.


def test_article_http_429_is_reported_as_audit_rate_limit_not_broken_page(monkeypatch, tmp_path):
    import blogger_seo_audit as audit

    feed = {"feed": {"entry": [{
        "title": {"$t": "إجراءات قانونية في مصر"},
        "content": {"$t": "<p>" + ("محتوى قانوني " * 80) + "</p>"},
        "link": [{"rel": "alternate", "href": "https://askmahmoudkhyrat.blogspot.com/2026/10/rate-limited.html"}],
    }]}}
    sitemap = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://askmahmoudkhyrat.blogspot.com/2026/10/rate-limited.html</loc></url></urlset>'

    def fake_get(url, **kwargs):
        if "feeds/posts/default" in url:
            return FakeResponse(url, 200, json.dumps(feed, ensure_ascii=False))
        if "sitemap.xml" in url:
            return FakeResponse(url, 200, sitemap)
        if "robots.txt" in url:
            return FakeResponse(url, 200, "User-agent: *")
        return FakeResponse("https://www.google.com/sorry/index", 429, "rate limited")

    monkeypatch.setattr(audit.requests, "get", fake_get)
    monkeypatch.setattr(audit.requests, "Session", lambda: type("Session", (), {
        "headers": {},
        "get": staticmethod(fake_get),
    })())
    report = run(str(tmp_path / "audit-429"))
    assert any(x["code"] == "ARTICLE_FETCH_RATE_LIMITED" for x in report["findings"])
    assert not any(x["code"] == "ARTICLE_HTTP_ERROR" and x.get("severity") == "HIGH" for x in report["findings"])



def test_extract_structured_data_supports_graph_and_multiple_types():
    from blogger_seo_audit import extract_structured_data

    html = """
    <script type="application/ld+json">
    {"@context":"https://schema.org","@graph":[
      {"@type":"BlogPosting","headline":"عنوان المقال"},
      {"@type":["Person","Organization"],"name":"اسأل محمود"}
    ]}
    </script>
    """
    types, invalid = extract_structured_data(html)
    assert set(types) == {"BlogPosting", "Organization", "Person"}
    assert invalid == 0


def test_extract_structured_data_reports_malformed_json_ld():
    from blogger_seo_audit import extract_structured_data

    types, invalid = extract_structured_data(
        '<script type="application/ld+json">{bad json}</script>'
    )
    assert types == []
    assert invalid == 1


def test_open_graph_detection_ignores_attribute_order():
    from blogger_seo_audit import has_meta_property

    assert has_meta_property(
        '<meta content="عنوان المقال" property="og:title">', "og:title"
    )
    assert not has_meta_property(
        '<meta content="" property="og:description">', "og:description"
    )

def test_run_flags_repeated_meta_descriptions_across_articles(monkeypatch, tmp_path):
    import blogger_seo_audit as audit

    entries = []
    for slug in ("a", "b"):
        entries.append({
            "title": {"$t": f"موضوع قانوني {slug}"},
            "content": {"$t": "<p>" + ("محتوى قانوني مفيد " * 80) + "</p>"},
            "link": [{"rel": "alternate", "href": f"https://askmahmoudkhyrat.blogspot.com/2026/10/{slug}.html"}],
        })
    feed = {"feed": {"entry": entries}}
    sitemap = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
        f"<url><loc>https://askmahmoudkhyrat.blogspot.com/2026/10/{slug}.html</loc></url>"
        for slug in ("a", "b")
    ) + "</urlset>"
    page_html = (
        "<html><head><title>موضوع قانوني</title>"
        '<meta name="description" content="وصف عام مكرر لا يعبر عن موضوع كل مقال قانوني بصورة مستقلة">'
        '<link rel="canonical" href="https://askmahmoudkhyrat.blogspot.com/2026/10/a.html">'
        "</head><body><h1>موضوع قانوني</h1></body></html>"
    )

    def fake_get(url, **kwargs):
        if "feeds/posts/default" in url:
            return FakeResponse(url, 200, json.dumps(feed, ensure_ascii=False))
        if "sitemap.xml" in url:
            return FakeResponse(url, 200, sitemap)
        if "robots.txt" in url:
            return FakeResponse(url, 200, "User-agent: *")
        return FakeResponse(url, 200, page_html)

    monkeypatch.setattr(audit.requests, "get", fake_get)
    monkeypatch.setattr(audit.requests, "Session", lambda: type("Session", (), {
        "headers": {},
        "get": staticmethod(fake_get),
    })())
    report = run(str(tmp_path / "duplicate-meta"))
    assert report["summary"]["articles_with_duplicate_meta_descriptions"] == 2
    assert len(report["duplicate_meta_description_groups"]) == 1
    assert sum(1 for item in report["findings"] if item["code"] == "DUPLICATE_META_DESCRIPTION") == 2

