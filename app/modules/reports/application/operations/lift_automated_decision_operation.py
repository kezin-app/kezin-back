from datetime import datetime
from uuid import UUID

from app.common.contracts.automated_decisions import AutomatedDecisionNotActive
from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.entities import AutomatedDecisionRecord
from app.modules.reports.domain.enums import AutomatedDecisionStatus, LiftReason
from app.modules.reports.domain.events import automated_decision_lifted_event
from app.modules.reports.domain.interfaces.repositories import AutomatedDecisionRepository


async def lift_automated_decision(
    decision_id: UUID,
    reason: LiftReason,
    *,
    decisions: AutomatedDecisionRepository,
    outbox: EventOutbox,
    now: datetime,
) -> AutomatedDecisionRecord:
    """Lift an applied decision and emit `reports.automated_decision.lifted` (reports.md §7).

    The row is locked first; a decision already lifted or missing raises
    `AutomatedDecisionNotActive`, so a second caller does nothing. Returns the decision as it
    was before the lift. It never commits.
    """
    decision = await decisions.lock(decision_id)
    if decision is None or decision.status is not AutomatedDecisionStatus.APPLIED:
        raise AutomatedDecisionNotActive
    await decisions.lift(decision_id, reason, now)
    await outbox.emit(automated_decision_lifted_event(decision, lift_reason=reason, lifted_at=now))
    return decision
