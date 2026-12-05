"""The per-author send limit (chats.md §2 "Rate limit"; BRQ-09 A6, AC6; Decision D-19): at most
10 messages in a rolling minute over all chats; the 11th starts a one-minute pause."""

from collections.abc import Sequence
from datetime import datetime, timedelta


def fallback_retry_at(
    recent_sent_at: Sequence[datetime], *, limit: int, window: timedelta
) -> datetime | None:
    """The database fallback when Redis is unreachable (Decision D-CHT-4): `recent_sent_at` holds
    the author's message times inside the window, oldest first. None when one more message fits;
    otherwise the moment the window has room again. The fallback keeps no pause."""
    if len(recent_sent_at) < limit:
        return None
    return recent_sent_at[len(recent_sent_at) - limit] + window
