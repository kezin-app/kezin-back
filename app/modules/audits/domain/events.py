"""Events audits emits through the platform outbox (`_events.md`; BRQ-13 A17, AC13); registered
in app/core."""

from typing import Final

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.audits.domain.entities import ActionEntryFields

EMERGENCY_ACTION_RECORDED: Final = "audits.emergency_action.recorded"

AUDITS_EVENTS: Final = (EventDefinition(EMERGENCY_ACTION_RECORDED),)


def emergency_action_recorded_event(entry: ActionEntryFields) -> DomainEvent:
    """`audits.emergency_action.recorded` v1: an action entry of an emergency-admin session.
    Notifications alerts the other super admins."""
    return DomainEvent(
        name=EMERGENCY_ACTION_RECORDED,
        aggregate_id=entry.id,
        payload={
            "entry_id": entry.id,
            "actor_id": entry.actor_id,
            "action": entry.action,
            "object_type": entry.object_type,
            "object_id": entry.object_id,
            "occurred_at": entry.occurred_at,
        },
    )
