"""The authority countdown (BRQ-13 S5 step 2, R10, A14, AC11; NFR-11).

`authority_due_at` is `discovered_at` plus one working day on the official calendar
(Q-INCIDENTS-1: the countdown starts at discovery); the walk itself is the
`WorkingDayCalendarReader`. Every flag is computed here from the server clock, never by a client.
"""

from datetime import datetime
from typing import Final

from app.modules.incidents.domain.enums import IncidentClassification

AUTHORITY_WORKING_DAYS: Final = 1


def is_discovered_in_future(discovered_at: datetime, now: datetime) -> bool:
    """A discovery time later than the server clock is refused (`INCIDENT_DISCOVERED_IN_FUTURE`)."""
    return discovered_at > now


def is_authority_overdue(
    *,
    authority_due_at: datetime,
    authority_notified_at: datetime | None,
    classification: IncidentClassification,
    now: datetime,
) -> bool:
    """True when the deadline has passed, the authority was not notified and the incident is not
    assessed as "not a personal-data breach" (SPEC DEC-I7). A closed incident keeps the flag it
    had: a breach closes only after the authority was notified."""
    if authority_notified_at is not None:
        return False
    if classification is IncidentClassification.NOT_PERSONAL_DATA_BREACH:
        return False
    return now > authority_due_at
