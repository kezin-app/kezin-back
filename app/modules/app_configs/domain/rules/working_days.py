"""Working-day arithmetic over the calendar overrides (app_configs.md §2.4, D-29).

A day without an override is working Monday to Friday. Days are Asia/Almaty dates and the time
of day of the start is kept.
"""

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ALMATY = ZoneInfo("Asia/Almaty")
_SATURDAY = 5


def is_working_day(day: date, overrides: Mapping[date, bool]) -> bool:
    override = overrides.get(day)
    if override is not None:
        return override
    return day.weekday() < _SATURDAY


def lookup_window_days(days: int) -> int:
    """Calendar days after the start that one query covers."""
    return days * 2 + 14


def add_working_days(
    start: datetime, days: int, overrides: Mapping[date, bool], covered_until: date
) -> datetime | None:
    """`days` working days after `start`, in Asia/Almaty; `None` when the walk needs a day
    after `covered_until`, where `overrides` is not loaded (the caller loads more)."""
    if days < 0:
        raise ValueError("days must not be negative")
    current = start.astimezone(ALMATY)
    remaining = days
    while remaining > 0:
        current += timedelta(days=1)
        if current.date() > covered_until:
            return None
        if is_working_day(current.date(), overrides):
            remaining -= 1
    return current
