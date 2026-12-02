import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import AutomatedDecisionNotActive
from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.use_cases.lift_automated_decision import (
    LiftAutomatedDecisionUseCase,
)
from app.modules.reports.domain.enums import LiftReason
from app.modules.reports.domain.interfaces.repositories import (
    AutomatedDecisionRepository,
    CaseClosingRepository,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 200


@dataclass(frozen=True)
class ExpireAutomatedDecisionsResult:
    lifted: int
    failed: int


class ExpireAutomatedDecisionsUseCase:
    """`reports.expire_automated_decisions` (reports.md §7; BRQ-07 A6, R5).

    The only expiry clock of automated decisions (AD-17): decisions whose `ends_at` passed are
    lifted with `LiftReason.EXPIRED` and emit `reports.automated_decision.lifted`; invitations
    and participations run none. The row is re-read under its lock at fire time (AD-5): one
    already lifted is skipped. One decision runs in a savepoint, so a failing one rolls back
    alone, is logged at ERROR and is left for the next run. One clock reading.
    """

    def __init__(
        self,
        decisions: AutomatedDecisionRepository,
        cases: CaseClosingRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._decisions = decisions
        self._cases = cases
        self._media = media
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self) -> ExpireAutomatedDecisionsResult:
        now = self._clock()
        lifted = failed = 0
        for decision_id in await self._decisions.list_expired(now, BATCH_SIZE):
            try:
                async with self._session.begin_nested():
                    done = await self._expire_one(decision_id, now)
            except Exception:
                logger.exception(
                    "reports_automated_decision_expiry_failed decision_id=%s", decision_id
                )
                failed += 1
            else:
                lifted += 1 if done else 0
        return ExpireAutomatedDecisionsResult(lifted, failed)

    async def _expire_one(self, decision_id: UUID, now: datetime) -> bool:
        current = await self._decisions.lock(decision_id)
        if current is None or current.ends_at is None or current.ends_at > now:
            return False
        try:
            await LiftAutomatedDecisionUseCase(
                self._decisions, self._cases, self._media, self._outbox, self._session
            ).execute(decision_id, LiftReason.EXPIRED, now)
        except AutomatedDecisionNotActive:
            return False
        return True
