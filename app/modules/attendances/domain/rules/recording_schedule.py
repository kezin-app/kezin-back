"""When the two timed jobs of an event fire and what the sweep repairs (attendances.md §7;
BRQ-06 R11, S4 step 1)."""

from datetime import UTC, datetime, timedelta
from typing import Final

EVALUATION_DELAY: Final = timedelta(hours=24)
# The sweep repairs runs due within this window. An event frozen longer than this is left to its
# resume, which requests both jobs again (story 17-2), so a long-hidden event is not re-read every
# five minutes forever.
SWEEP_LOOKBACK: Final = timedelta(days=7)


def author_record_at(start_at: datetime) -> datetime:
    """The author-record job fires at the start (R11)."""
    return start_at.astimezone(UTC)


def evaluation_at(end_at: datetime) -> datetime:
    """The evaluation fires at end + 24 h, when the check-off window closes (S4 step 1, A7)."""
    return end_at.astimezone(UTC) + EVALUATION_DELAY


def author_record_due(start_at: datetime, now: datetime) -> bool:
    return now >= author_record_at(start_at)


def evaluation_due(end_at: datetime, now: datetime) -> bool:
    return now >= evaluation_at(end_at)
