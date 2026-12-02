from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.entities import NewAutomatedDecision
from app.modules.reports.domain.events import automated_decision_applied_event
from app.modules.reports.domain.interfaces.repositories import AutomatedDecisionRepository


async def record_automated_decision(
    decision: NewAutomatedDecision,
    *,
    decisions: AutomatedDecisionRepository,
    outbox: EventOutbox,
) -> tuple[UUID, bool]:
    """Record a measure and emit `reports.automated_decision.applied` (BRQ-11 R7).

    Returns the decision id and whether it is new. A user who already has an applied decision of
    the type (one per event for `event_auto_hide`) gets the existing id: no second row and no
    event. The unique indexes decide a race. It never commits.
    """
    existing = await decisions.find_applied(
        decision.user_id, decision.decision_type.value, decision.subject_id
    )
    if existing is not None:
        return existing.id, False
    if not await decisions.add(decision):
        raced = await decisions.find_applied(
            decision.user_id, decision.decision_type.value, decision.subject_id
        )
        if raced is None:
            raise RuntimeError("an automated decision was rejected without a rival")
        return raced.id, False
    await outbox.emit(automated_decision_applied_event(decision))
    return decision.id, True
