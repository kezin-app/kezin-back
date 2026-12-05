"""The deadline of a data export request (requests-design.md §Export projection; Q-REQUESTS-2)."""

from datetime import date, datetime, time
from typing import Final
from zoneinfo import ZoneInfo

ALMATY: Final = ZoneInfo("Asia/Almaty")


def export_deadline(due_on: date) -> datetime:
    """`deadline_at` of an export is its `due_on` day: the start of that day in Asia/Almaty, so a
    client shows the due date in the service's time zone."""
    return datetime.combine(due_on, time.min, tzinfo=ALMATY)
