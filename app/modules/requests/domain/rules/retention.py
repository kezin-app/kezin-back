"""How long a completed request stays in My requests (BRQ-02 R13)."""

from datetime import datetime, timedelta

RETENTION = timedelta(days=365)


def completed_after(now: datetime) -> datetime:
    """Rows completed before this moment are past the 12 months and no longer shown."""
    return now - RETENTION
