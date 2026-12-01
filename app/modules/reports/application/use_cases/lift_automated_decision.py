from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.operations.close_case_operation import close_case
from app.modules.reports.application.operations.lift_automated_decision_operation import (
    lift_automated_decision,
)
from app.modules.reports.domain.entities import AutomatedDecisionRecord
from app.modules.reports.domain.enums import AppealOutcome, CaseStatus, CloseReason, LiftReason
from app.modules.reports.domain.interfaces.repositories import (
    AutomatedDecisionRepository,
    CaseClosingRepository,
)

# Lift reasons that end the objection of the user too: the measure is gone before a moderator
# looked at it (BRQ-11 A10). `appeal_upheld` and `moderator_lifted` belong to the moderator who
# answers the appeal.
RESOLVES_APPEAL = frozenset({LiftReason.METRIC_RECOVERED, LiftReason.EXPIRED})


class LiftAutomatedDecisionUseCase:
    """Lift an applied automated decision (reports.md §7; BRQ-11 A10, AC9; AD-17).

    Locks and lifts the decision, emits `reports.automated_decision.lifted` and, when the metric
    recovered or the cooldown expired, closes an open appeal of the decision as `resolved` in the
    same transaction. Raises `AutomatedDecisionNotActive` when the decision is already lifted.
    Called by the metric recovery, the expiry job and the moderator flows of later stories. It
    runs on the caller's session and never commits.
    """

    def __init__(
        self,
        decisions: AutomatedDecisionRepository,
        cases: CaseClosingRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
    ) -> None:
        self._decisions = decisions
        self._cases = cases
        self._media = media
        self._outbox = outbox
        self._session = session

    async def execute(
        self, decision_id: UUID, reason: LiftReason, now: datetime
    ) -> AutomatedDecisionRecord:
        decision = await lift_automated_decision(
            decision_id, reason, decisions=self._decisions, outbox=self._outbox, now=now
        )
        if reason in RESOLVES_APPEAL:
            await self._resolve_open_appeal(decision_id, now)
        return decision

    async def _resolve_open_appeal(self, decision_id: UUID, now: datetime) -> None:
        appeal_id = await self._decisions.find_open_appeal(decision_id)
        if appeal_id is None:
            return
        appeal = await self._cases.lock_case(appeal_id)
        if appeal is None or appeal.status is CaseStatus.CLOSED:
            return
        await close_case(
            appeal,
            CloseReason.RESOLVED_AUTOMATICALLY,
            appeal_outcome=AppealOutcome.RESOLVED,
            cases=self._cases,
            media=self._media,
            outbox=self._outbox,
            session=self._session,
            now=now,
        )
