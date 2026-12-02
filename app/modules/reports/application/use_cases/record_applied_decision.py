from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from app.common.events.outbox import EventOutbox
from app.modules.reports.application.operations.record_automated_decision_operation import (
    record_automated_decision,
)
from app.modules.reports.domain.enums import AutomatedDecisionType
from app.modules.reports.domain.interfaces.repositories import AutomatedDecisionRepository
from app.modules.reports.domain.rules.automated_decisions import new_decision


@dataclass(frozen=True)
class RecordAppliedDecisionCommand:
    user_id: UUID
    decision_type: AutomatedDecisionType
    source_module: str
    subject_type: str | None
    subject_id: UUID | None
    metric_name: str
    metric_value: int
    threshold: int
    unit: str
    applied_at: datetime


class RecordAppliedDecisionUseCase:
    """`AutomatedDecisionService.record_applied` (reports.md §5.1; BRQ-11 R7; AD-17).

    Reports sets `ends_at`; a second call for a user who already has the applied decision
    returns its id with no second row and no event. It runs on the caller's session through
    the given repository and outbox and never commits.
    """

    def __init__(self, decisions: AutomatedDecisionRepository, outbox: EventOutbox) -> None:
        self._decisions = decisions
        self._outbox = outbox

    async def execute(self, command: RecordAppliedDecisionCommand) -> UUID:
        decision = new_decision(
            decision_id=uuid4(),
            user_id=command.user_id,
            decision_type=command.decision_type,
            source_module=command.source_module,
            subject_type=command.subject_type,
            subject_id=command.subject_id,
            metric_name=command.metric_name,
            metric_value=command.metric_value,
            threshold=command.threshold,
            unit=command.unit,
            applied_at=command.applied_at,
            now=command.applied_at,
        )
        decision_id, _ = await record_automated_decision(
            decision, decisions=self._decisions, outbox=self._outbox
        )
        return decision_id
