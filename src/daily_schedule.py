from __future__ import annotations

from datetime import date


# Compatibility window retained for callers that display the allowed publishing range.
# The active schedule is intentionally fixed at 22:00 Cairo time.
START_HOUR = 10
END_HOUR = 22
PUBLISH_HOUR = 22
PUBLISH_MINUTE = 0


def daily_posting_times(year: int, month: int, day: int) -> tuple[str]:
    """Return the single daily publishing slot: 22:00 Africa/Cairo."""
    # Keep the date arguments in the API for planner compatibility.
    date(year, month, day)
    return (f"{PUBLISH_HOUR:02d}:{PUBLISH_MINUTE:02d}",)
