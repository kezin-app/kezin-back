"""The week of Weekly Attended Participations: the Monday of the Asia/Almaty calendar day of an
event start (BRQ-06 R7; analytics.md §2.2 `week_start`). Asia/Almaty is UTC+5 all year."""

from datetime import date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

METRICS_TIMEZONE: Final = ZoneInfo("Asia/Almaty")


def metric_week_start(start_at: datetime) -> date:
    """The Monday (Asia/Almaty) of the week holding `start_at`; `start_at` must be aware."""
    if start_at.tzinfo is None:
        raise ValueError("start_at must be timezone-aware")
    day = start_at.astimezone(METRICS_TIMEZONE).date()
    return day - timedelta(days=day.weekday())
