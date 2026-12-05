import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import StaffRole
from app.common.contracts.staff_alerts import StaffAlertService
from app.modules.incidents.domain.entities import DeadlineCandidate
from app.modules.incidents.domain.interfaces.repositories import IncidentDeadlineRepository
from app.modules.incidents.domain.rules.authority_deadline import (
    DEADLINE_75_ALERT_TYPE,
    OVERDUE_ALERT_TYPE,
    deadline_marks,
)

logger = logging.getLogger(__name__)

BATCH_SIZE: Final = 500
# The staff who may read incidents (Q-INCIDENTS-3).
ALERT_ROLES: Final[tuple[StaffRole, ...]] = ("super_admin", "admin")
INCIDENT_OBJECT_TYPE: Final = "incident"


@dataclass(frozen=True)
class FlagIncidentDeadlinesResult:
    deadline_75: int
    overdue: int


class FlagIncidentDeadlinesUseCase:
    """`incidents.flag_deadlines` (incidents.md §7; BRQ-13 A14, NFR-11; SPEC CAP-8, DEC-I3,
    DEC-I7).

    An incident that is not closed, has no `authority_notified_at` and is not classified
    `not_personal_data_breach` gets `alerted_75_at` at 75 % of the time from `discovered_at` to
    `authority_due_at`, with staff alert `incident_deadline_75`, and `overdue_alerted_at` at
    100 %, with `incident_overdue`. Each flag is set once and its alert sent once. The alert
    names the incident number and id only, never incident text.

    The clock is read once. Write order per incident: (1) the conditional UPDATE of the flags,
    which repeats the candidate conditions and requires the flags it sets to be unset, so it is
    the claim and takes the row lock (a concurrent run, close or authority notice makes it match
    nothing and no alert is sent); (2) the alert on the same session. No other lock. The worker
    commits the whole run once (D-INC-7-3): a failure rolls back every flag with its alert and
    the retried run sends them again, so a flag is never set without its alert.
    """

    def __init__(
        self,
        deadlines: IncidentDeadlineRepository,
        alerts: StaffAlertService,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._deadlines = deadlines
        self._alerts = alerts
        self._session = session
        self._clock = clock

    async def execute(self) -> FlagIncidentDeadlinesResult:
        now = self._clock()
        deadline_75 = overdue = 0
        for candidate in await self._deadlines.list_deadline_candidates(now, BATCH_SIZE):
            alert_type = await self._flag(candidate, now)
            if alert_type == OVERDUE_ALERT_TYPE:
                overdue += 1
            elif alert_type == DEADLINE_75_ALERT_TYPE:
                deadline_75 += 1
        return FlagIncidentDeadlinesResult(deadline_75=deadline_75, overdue=overdue)

    async def _flag(self, candidate: DeadlineCandidate, now: datetime) -> str | None:
        """The alert type sent for this incident, or None when nothing was due or claimed."""
        marks = deadline_marks(
            discovered_at=candidate.discovered_at,
            authority_due_at=candidate.authority_due_at,
            alerted_75_at=candidate.alerted_75_at,
            overdue_alerted_at=candidate.overdue_alerted_at,
            now=now,
        )
        if not marks.deadline_75 and not marks.overdue:
            return None
        claimed = await self._deadlines.mark_deadline(
            candidate.id,
            alerted_75_at=now if marks.deadline_75 else None,
            overdue_alerted_at=now if marks.overdue else None,
        )
        if not claimed:
            return None
        # A late run that reaches both points sends the overdue alert only (D-INC-7-2).
        alert_type = OVERDUE_ALERT_TYPE if marks.overdue else DEADLINE_75_ALERT_TYPE
        params = {"incident_number": candidate.incident_number}
        if alert_type == DEADLINE_75_ALERT_TYPE:
            # The 75 % alert text names the deadline (notifications story 20-12).
            params["due_at"] = candidate.authority_due_at.isoformat()
        await self._alerts.send(
            self._session,
            alert_type,
            ALERT_ROLES,
            INCIDENT_OBJECT_TYPE,
            candidate.id,
            params,
        )
        logger.info(
            "incident_deadline_flagged incident_id=%s incident_number=%s alert_type=%s",
            candidate.id,
            candidate.incident_number,
            alert_type,
        )
        return alert_type
