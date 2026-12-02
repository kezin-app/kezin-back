from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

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


class RecoverDecisionMetricUseCase:
    """`AutomatedDecisionService.report_metric_recovered` (reports.md §5.1; BRQ-02 S3 step 5, R5;
    BRQ-11 A10).

    Lifts the decision with `LiftReason.METRIC_RECOVERED`, closes an open appeal as `resolved`
    and emits `reports.automated_decision.lifted`. Raises `AutomatedDecisionNotActive` when the
    decision was lifted or expired already; the caller ignores it. It runs on the caller's
    session and never commits; `at` is the caller's single clock reading.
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

    async def execute(self, decision_id: UUID, at: datetime) -> None:
        await LiftAutomatedDecisionUseCase(
            self._decisions, self._cases, self._media, self._outbox, self._session
        ).execute(decision_id, LiftReason.METRIC_RECOVERED, at)
