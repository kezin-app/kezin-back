"""Incident numbers `INC-YYYY-NNN` (`incidents.md` §2.1, §2.4).

The year is the Asia/Almaty year of the registration; the sequence restarts at 1 every year and
has no gaps (the counter row is locked by the registration until its commit).
"""

from datetime import datetime
from typing import Final
from zoneinfo import ZoneInfo

ALMATY: Final = ZoneInfo("Asia/Almaty")
MAX_SEQUENCE: Final = 999


def numbering_year(registered_at: datetime) -> int:
    """The Asia/Almaty year of an aware registration time."""
    return registered_at.astimezone(ALMATY).year


def incident_number(year: int, sequence: int) -> str:
    """`INC-2026-001` for the first incident of 2026."""
    if not 1 <= sequence <= MAX_SEQUENCE:
        raise ValueError("incident sequence out of range")
    return f"INC-{year:04d}-{sequence:03d}"
