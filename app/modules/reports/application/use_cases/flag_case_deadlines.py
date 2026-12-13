import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import StaffRole
from app.common.contracts.staff_alerts import StaffAlertService
from app.modules.reports.domain.interfaces.repositories import DeadlineRepository
from app.modules.reports.domain.rules.case_deadlines import (
    ALERT_ALERT_TYPE,
    OVERDUE_ALERT_TYPE,
    deadline_marks,
    effective_deadline,
)
from app.modules.reports.domain.rules.case_reply import awaits_answer

logger = logging.getLogger(__name__)

BATCH_SIZE = 500
# The staff who work the queue (BRQ-13 A2, R11).
ALERT_ROLES: tuple[StaffRole, ...] = ("super_admin", "admin", "moderator")
# `AdminStaffAlert.object_type` (notifications.admin.yaml): the Web Admin opens the case.
CASE_OBJECT_TYPE = "case"


@dataclass(frozen=True)
class FlagCaseDeadlinesResult:
    alerted: int
    overdue: int
    failed: int


class FlagCaseDeadlinesUseCase:
    """`reports.flag_case_deadlines` (reports.md §7; BRQ-13 A2, AC3; NFR-11).

    An unanswered case gets `deadline_alerted_at` at 80 % of the time to its deadline and
    `overdue_at` at 100 %, and staff are alerted through `StaffAlertService` (`case_deadline_80`,
    `case_overdue`; the alert names the case number, never a person). Each case is re-read under
    its lock at fire time (AD-5): one answered or marked since is skipped. One case runs in a
    savepoint, so a failing one rolls back alone and is left for the next run. One clock reading.
    """

    def __init__(
        self,
        deadlines: DeadlineRepository,
        alerts: StaffAlertService,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._deadlines = deadlines
        self._alerts = alerts
        self._session = session
        self._clock = clock

    async def execute(self) -> FlagCaseDeadlinesResult:
        now = self._clock()
        alerted = overdue = failed = 0
        for case_id in await self._deadlines.list_candidates(BATCH_SIZE):
            try:
                async with self._session.begin_nested():
                    result = await self._flag(case_id, now)
            except Exception:
                logger.exception("reports_case_deadline_failed case_id=%s", case_id)
                failed += 1
            else:
                alerted += result[0]
                overdue += result[1]
        return FlagCaseDeadlinesResult(alerted, overdue, failed)

    async def _flag(self, case_id: UUID, now: datetime) -> tuple[int, int]:
        case = await self._deadlines.lock_case(case_id)
        if case is None or not awaits_answer(case.kind, case.status):
            return 0, 0
        marks = deadline_marks(
            received_at=case.received_at,
            due_at=case.due_at,
            review_due_at=case.review_due_at,
            alerted=case.alerted,
            overdue=case.overdue,
            now=now,
        )
        if not marks.alert and not marks.overdue:
            return 0, 0
        await self._deadlines.mark(
            case.id,
            alerted_at=now if marks.alert or marks.overdue else None,
            overdue_at=now if marks.overdue else None,
        )
        alert_type = OVERDUE_ALERT_TYPE if marks.overdue else ALERT_ALERT_TYPE
        params = {"case_number": case.case_number}
        if not marks.overdue:
            # The 80 % alert names the deadline (notifications `case_deadline_80` text).
            params["due_at"] = effective_deadline(case.due_at, case.review_due_at).isoformat()
        await self._alerts.send(
            self._session,
            alert_type,
            ALERT_ROLES,
            CASE_OBJECT_TYPE,
            case.id,
            params,
        )
        return (0, 1) if marks.overdue else (1, 0)
