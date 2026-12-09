from __future__ import annotations

from datetime import date


PUBLISH_HOUR = 22
PUBLISH_MINUTE = 0


def daily_posting_times(year: int, month: int, day: int) -> tuple[str]:
    """Return the single daily publishing slot: 22:00 Africa/Cairo."""
    # Keep the date arguments in the API for planner compatibility.
    date(year, month, day)
    return (f"{PUBLISH_HOUR:02d}:{PUBLISH_MINUTE:02d}",)
