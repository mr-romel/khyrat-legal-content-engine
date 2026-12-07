from datetime import datetime, timezone
import importlib.util
from pathlib import Path


# Load the production module by absolute path under a unique name. The generic
# module name "main" can be pre-populated by another test/plugin during a full
# suite run, causing these scheduler assertions to exercise a different module.
MAIN_PATH = Path(__file__).resolve().parents[1] / "src" / "main.py"
SPEC = importlib.util.spec_from_file_location("_khyrat_scheduler_main_under_test", MAIN_PATH)
assert SPEC is not None and SPEC.loader is not None
MAIN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MAIN)

_is_due = MAIN._is_due
_failed_retry = MAIN._failed_retry
_is_blogger_only_trend_row = MAIN._is_blogger_only_trend_row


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

    assert _is_blogger_only_trend_row(ready)
    assert not _is_due(ready, now)
    assert not _failed_retry(failed, now)


def test_blogger_trend_marker_is_enough_even_without_special_row_id():
    row = {
        "ID": "ordinary-id",
        "ملاحظات": "BLOGGER_ONLY_TREND; source=Egypt trends",
        "الحالة": "READY",
    }
    assert _is_blogger_only_trend_row(row)
    assert not _is_due(row, datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc))
