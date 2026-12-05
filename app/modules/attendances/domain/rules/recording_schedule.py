"""When the two timed jobs of an event fire (attendances.md §7; BRQ-06 R11, S4 step 1)."""

from datetime import UTC, datetime, timedelta
from typing import Final

EVALUATION_DELAY: Final = timedelta(hours=24)


def author_record_at(start_at: datetime) -> datetime:
    """The author-record job fires at the start (R11)."""
    return start_at.astimezone(UTC)


def evaluation_at(end_at: datetime) -> datetime:
    """The evaluation fires at end + 24 h, when the check-off window closes (S4 step 1, A7)."""
    return end_at.astimezone(UTC) + EVALUATION_DELAY
