"""Profile figures computed from stored facts and the stats ports (BRQ-02 S1.1-S2.2, R3).

`months_on_platform` counts whole months since registration on Asia/Almaty dates. The
reputation block exists only once the person has held a recorded event, and its attendance rate
only from 3 recorded events.
"""

from datetime import datetime
from typing import Final

from app.modules.users.domain.rules.age import almaty_date

ATTENDANCE_RATE_MIN_RECORDED_EVENTS: Final = 3


def months_on_platform(created_at: datetime, now: datetime) -> int:
    """Whole months from the registration date to today; never negative."""
    start = almaty_date(created_at)
    today = almaty_date(now)
    months = (today.year - start.year) * 12 + (today.month - start.month)
    if today.day < start.day:
        months -= 1
    return max(months, 0)


def has_reputation(events_held: int) -> bool:
    return events_held > 0


def shown_attendance_rate(recorded_events_held: int, rate_percent: int | None) -> int | None:
    """The rate, or `None` below 3 recorded events held."""
    if recorded_events_held < ATTENDANCE_RATE_MIN_RECORDED_EVENTS:
        return None
    return rate_percent
