"""The reporting week of Weekly Attended Participations: Monday 00:00 to the next Monday 00:00,
Asia/Almaty (BRQ-06 R7, AC10)."""

from datetime import date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

REPORTING_TIMEZONE: Final = ZoneInfo("Asia/Almaty")


def reporting_week_bounds(week_start: date) -> tuple[datetime, datetime]:
    """The half-open window `[Monday 00:00, next Monday 00:00)` of the week holding `week_start`;
    a date that is not a Monday stands for its own week."""
    monday = week_start - timedelta(days=week_start.weekday())
    start = datetime.combine(monday, time.min, tzinfo=REPORTING_TIMEZONE)
    end = datetime.combine(monday + timedelta(days=7), time.min, tzinfo=REPORTING_TIMEZONE)
    return start, end
