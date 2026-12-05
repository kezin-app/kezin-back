"""The authority countdown (BRQ-13 S5 step 2, R10, A14, AC11; NFR-11).

`authority_due_at` is `discovered_at` plus one working day on the official calendar
(Q-INCIDENTS-1: the countdown starts at discovery); the walk itself is the
`WorkingDayCalendarReader`. Every flag is computed here from the server clock, never by a client.
"""

from dataclasses import dataclass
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


# Staff alerts of the countdown (incidents.md §7; SPEC DEC-I3). Rendered by notifications.
DEADLINE_75_ALERT_TYPE: Final = "incident_deadline_75"
OVERDUE_ALERT_TYPE: Final = "incident_overdue"
DEADLINE_ALERT_FRACTION: Final = 0.75


def deadline_75_point(*, discovered_at: datetime, authority_due_at: datetime) -> datetime:
    """75 % of the time from discovery to the authority deadline (incidents.md §7)."""
    return discovered_at + (authority_due_at - discovered_at) * DEADLINE_ALERT_FRACTION


@dataclass(frozen=True)
class DeadlineMarks:
    """Which countdown flags a run sets now. `overdue` implies `deadline_75` when the 75 % flag
    is still unset: a late run sets both, and staff get the overdue alert only (D-INC-7-2)."""

    deadline_75: bool
    overdue: bool


def deadline_marks(
    *,
    discovered_at: datetime,
    authority_due_at: datetime,
    alerted_75_at: datetime | None,
    overdue_alerted_at: datetime | None,
    now: datetime,
) -> DeadlineMarks:
    """The flags that are due and still unset. The caller has already excluded closed incidents,
    notified authorities and `not_personal_data_breach` (DEC-I7)."""
    overdue = overdue_alerted_at is None and now >= authority_due_at
    reached_75 = now >= deadline_75_point(
        discovered_at=discovered_at, authority_due_at=authority_due_at
    )
    return DeadlineMarks(deadline_75=alerted_75_at is None and reached_75, overdue=overdue)
