from search_console_sitemap import query_name_visibility, NAME_VARIANTS, CONTENT_GROUPS


class _Request:
    def __init__(self, phrase):
        self.phrase = phrase

    def execute(self):
        if self.phrase == "محمود خيرت":
            return {"rows": [
                {"keys": ["محمود خيرت المحامي"], "clicks": 2, "impressions": 10, "ctr": 0.2, "position": 3.0},
                {"keys": ["محمود خيرت"], "clicks": 1, "impressions": 5, "ctr": 0.2, "position": 5.0},
            ]}
        return {"rows": []}


class _SearchAnalytics:
    def query(self, siteUrl, body):
        phrase = body["dimensionFilterGroups"][0]["filters"][0]["expression"]
        assert body["startDate"] and body["endDate"]
        assert body["dimensions"] == ["query"]
        return _Request(phrase)


class _Client:
    def searchanalytics(self):
        return _SearchAnalytics()


def test_visibility_report_covers_identity_and_legal_topic_groups():
    report = query_name_visibility(_Client())
    assert [row["phrase"] for row in report["phrases"]] == NAME_VARIANTS
    assert [row["phrase"] for row in report["contentGroups"]] == CONTENT_GROUPS
    identity = next(row for row in report["phrases"] if row["phrase"] == "محمود خيرت")
    assert identity["clicks"] == 3
    assert identity["impressions"] == 15
    assert identity["averagePosition"] == (3 * 10 + 5 * 5) / 15
    assert any("overlap" in note.lower() for note in report["measurementNotes"])
    assert all("dataAvailable" in row for row in report["phrases"] + report["contentGroups"])


def test_search_console_opportunity_ids_are_stable_across_processes():
    from search_console_intelligence import build_opportunities

    row = {
        "query": "هل يجوز فصل الموظف في مصر؟",
        "page": "https://askmahmoudkhyrat.blogspot.com/p/law.html",
        "clicks": 1.0,
        "impressions": 120.0,
        "ctr": 0.008,
        "position": 12.0,
        "intent": "QUESTION",
        "opportunity": 60.0,
    }
    first = build_opportunities([row])
    second = build_opportunities([row])
    assert first == second
    assert first[0][0].startswith("OPP-")
    assert len(first[0][0]) == 16


def test_search_console_snapshot_is_idempotent_within_same_day(monkeypatch):
    import search_console_intelligence as intelligence

    store = {
        "SearchConsole": [["Captured At", "Query", "Page"]],
        "KeywordMap": [["Keyword", "Page"]],
        "ContentOpportunities": [["Opportunity ID"]],
        "ContentRefreshQueue": [["Page", "Keyword"]],
        "MonetizationMap": [["Keyword", "Service"]],
    }
    appended = []

    def fake_get_values(service, spreadsheet_id, range_name):
        sheet = range_name.split("!")[0]
        return store[sheet]

    def fake_append(service, spreadsheet_id, sheet_name, row):
        appended.append((sheet_name, row))
        store[sheet_name].append(row)

    monkeypatch.setattr(intelligence, "_ensure_sheet", lambda *args: None)
    monkeypatch.setattr(intelligence, "get_values", fake_get_values)
    monkeypatch.setattr(intelligence, "_append", fake_append)

    rows = [{
        "query": "هل يجوز فصل الموظف في مصر؟",
        "page": "https://askmahmoudkhyrat.blogspot.com/p/law.html",
        "clicks": 1.0, "impressions": 120.0, "ctr": 0.008,
        "position": 12.0, "intent": "QUESTION", "opportunity": 60.0,
    }]
    intelligence.write_snapshot(rows, object(), "sheet-id")
    first_count = len(appended)
    intelligence.write_snapshot(rows, object(), "sheet-id")
    assert first_count > 0
    assert len(appended) == first_count


def test_site_level_search_console_totals_are_fetched_without_dimensions(monkeypatch):
    import search_console_intelligence as intelligence

    class Request:
        def execute(self):
            return {"rows": [{
                "clicks": 4, "impressions": 80, "ctr": 0.05, "position": 9.5,
            }]}

    class Analytics:
        def query(self, siteUrl, body):
            assert siteUrl == "https://askmahmoudkhyrat.blogspot.com/"
            assert "dimensions" not in body
            assert body["dataState"] == "final"
            return Request()

    class Client:
        def searchanalytics(self):
            return Analytics()

    monkeypatch.setenv("SEARCH_CONSOLE_SITE_URL", "https://askmahmoudkhyrat.blogspot.com/")
    monkeypatch.setattr(intelligence, "_service", lambda: Client())
    assert intelligence.query_search_console_totals(28) == {
        "clicks": 4.0, "impressions": 80.0, "ctr": 0.05, "position": 9.5,
    }
