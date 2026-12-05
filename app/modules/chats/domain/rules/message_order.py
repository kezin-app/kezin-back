"""Message times are strictly increasing per chat (Decision D-19), so history cursors never skip
or repeat a message (BRQ-09 S1 step 4)."""

from datetime import datetime, timedelta
from typing import Final

MIN_STEP: Final = timedelta(microseconds=1)


def next_message_created_at(previous: datetime | None, now: datetime) -> datetime:
    """`max(now, previous + 1 µs)`; the caller holds the per-chat lock."""
    if previous is None:
        return now
    return max(now, previous + MIN_STEP)
