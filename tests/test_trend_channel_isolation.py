from datetime import datetime, timezone

from main import _failed_retry, _is_blogger_only_trend_row, _is_due


def test_egypt_trend_rows_are_marked_blogger_only():
    row = {
        "ID": "EGTREND-1234567890ABCD",
        "نوع الجدولة": "EGYPT_TREND",
        "الحالة": "READY",
    }
    assert _is_blogger_only_trend_row(row)


def test_social_scheduler_rejects_blogger_only_trend_rows():
    ready = {
        "ID": "EGTREND-1234567890ABCD",
        "نوع الجدولة": "EGYPT_TREND",
        "الحالة": "READY",
        "تاريخ النشر": "2026-12-04",
        "ساعة النشر": "10:00",
    }
    failed = {**ready, "الحالة": "FAILED", "الموضوع": "موضوع ترند"}
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)

    assert not _is_due(ready, now)
    assert not _failed_retry(failed, now)


def test_blogger_trend_marker_is_enough_even_without_special_row_id():
    row = {
        "ID": "ordinary-id",
        "ملاحظات": "BLOGGER_ONLY_TREND; source=Egypt trends",
        "الحالة": "READY",
    }
    assert _is_blogger_only_trend_row(row)
