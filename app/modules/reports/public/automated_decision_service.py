"""`AutomatedDecisionService`: the writing port participations calls (reports.md §5.1; AD-17).

It runs on the caller's session and never commits. Reports sets `ends_at` itself and alone decides
when a measure is lifted and with which `LiftReason`; participations reports the metric.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.use_cases.record_applied_decision import (
    RecordAppliedDecisionCommand,
    RecordAppliedDecisionUseCase,
)
from app.modules.reports.application.use_cases.recover_decision_metric import (
    RecoverDecisionMetricUseCase,
)
from app.modules.reports.domain.enums import AutomatedDecisionType
from app.modules.reports.domain.interfaces.repositories import (
    AutomatedDecisionRepository,
    CaseClosingRepository,
)

PARTICIPATIONS_MODULE = "participations"


class ReportsAutomatedDecisionService:
    def __init__(
        self,
        *,
        decisions_for: Callable[[AsyncSession], AutomatedDecisionRepository],
        cases_for: Callable[[AsyncSession], CaseClosingRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        media: MediaAttachmentService,
    ) -> None:
        self._decisions_for = decisions_for
        self._cases_for = cases_for
        self._outbox_for = outbox_for
        self._media = media

    async def record_applied(
        self,
        session: AsyncSession,
        user_id: UUID,
        decision_type: Literal["approval_only_joining"],
        subject_type: Literal["event"],
        subject_id: UUID,
        metric_name: Literal["attendance_last_10_confirmed"],
        metric_value: int,
        threshold: int,
        applied_at: datetime,
    ) -> UUID:
        """Record the reliability restriction. A second call for a user who already has the
        applied decision returns its id with no second row and no event."""
        return await RecordAppliedDecisionUseCase(
            self._decisions_for(session), self._outbox_for(session)
        ).execute(
            RecordAppliedDecisionCommand(
                user_id=user_id,
                decision_type=AutomatedDecisionType(decision_type),
                source_module=PARTICIPATIONS_MODULE,
                subject_type=subject_type,
                subject_id=subject_id,
                metric_name=metric_name,
                metric_value=metric_value,
                threshold=threshold,
                unit="percent",
                applied_at=applied_at,
            )
        )

    async def report_metric_recovered(
        self, session: AsyncSession, decision_id: UUID, metric_value: int, at: datetime
    ) -> None:
        """Lift with `metric_recovered`; raises `AutomatedDecisionNotActive` when it was lifted
        or expired already, and the caller ignores that."""
        await RecoverDecisionMetricUseCase(
            self._decisions_for(session),
            self._cases_for(session),
            self._media,
            self._outbox_for(session),
            session,
        ).execute(decision_id, at)
