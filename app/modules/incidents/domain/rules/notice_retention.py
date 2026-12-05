"""How long a user notice keeps its recipients' ids (incidents.md §2.3; Decision D-27; SPEC
DEC-I1).

The ids of the users a notice went to are erased 12 months after the incident closes; the
recipient count stays, so the register still shows how many people were told.
"""

import calendar
from datetime import datetime
from typing import Final

NOTICE_RECIPIENTS_RETENTION_MONTHS: Final = 12


def recipients_erasable_closed_before(now: datetime) -> datetime:
    """Notices of incidents closed strictly before this time have their recipients erased: the
    same calendar day and time 12 months back (29 February maps to 28 February)."""
    index = now.month - 1 - NOTICE_RECIPIENTS_RETENTION_MONTHS
    year, month = now.year + index // 12, index % 12 + 1
    day = min(now.day, calendar.monthrange(year, month)[1])
    return now.replace(year=year, month=month, day=day)
