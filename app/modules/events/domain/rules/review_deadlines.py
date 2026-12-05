from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

ALMATY = ZoneInfo("Asia/Almaty")
REVIEW_TARGET = timedelta(hours=2)
REVIEW_MAXIMUM = timedelta(hours=24)
WORKDAY_START = time(9, 0)
WORKDAY_END = time(23, 0)


def review_target_due_at(requested_at: datetime) -> datetime:
    """The decision target: two hours counted only inside 09:00-23:00 Asia/Almaty (BRQ-04 R10)."""
    cursor = requested_at.astimezone(ALMATY)
    remaining = REVIEW_TARGET
    while True:
        day_start = datetime.combine(cursor.date(), WORKDAY_START, tzinfo=ALMATY)
        day_end = datetime.combine(cursor.date(), WORKDAY_END, tzinfo=ALMATY)
        if cursor < day_start:
            cursor = day_start
        if cursor >= day_end:
            cursor = day_start + timedelta(days=1)
            continue
        available = day_end - cursor
        if remaining <= available:
            return (cursor + remaining).astimezone(requested_at.tzinfo)
        remaining -= available
        cursor = day_start + timedelta(days=1)


def review_due_at(requested_at: datetime) -> datetime:
    """The latest decision time, after which an event that is not `always_review` publishes."""
    return requested_at + REVIEW_MAXIMUM
