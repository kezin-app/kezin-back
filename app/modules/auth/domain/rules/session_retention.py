"""How long ended sessions are kept (auth.md §7; Decision D-10)."""

from datetime import datetime, timedelta
from typing import Final

ENDED_SESSION_RETENTION: Final = timedelta(days=30)


def ended_session_cutoff(now: datetime) -> datetime:
    """Sessions that expired or were revoked before this instant are purged."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("the purge time must be timezone-aware")
    return now - ENDED_SESSION_RETENTION
