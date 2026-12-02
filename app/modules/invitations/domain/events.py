"""Events invitations emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event."""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.events.envelope import DomainEvent, EventDefinition

INVITATION_SENT: Final = "invitations.invitation.sent"
INVITATION_SENT_VERSION: Final = 1
SENDER_RESTRICTION_APPLIED: Final = "invitations.sender_restriction.applied"
SENDER_RESTRICTION_APPLIED_VERSION: Final = 1
SENDER_RESTRICTION_LIFTED: Final = "invitations.sender_restriction.lifted"
SENDER_RESTRICTION_LIFTED_VERSION: Final = 2

INVITATIONS_EVENTS: Final = (
    EventDefinition(INVITATION_SENT, INVITATION_SENT_VERSION),
    EventDefinition(SENDER_RESTRICTION_APPLIED, SENDER_RESTRICTION_APPLIED_VERSION),
    EventDefinition(SENDER_RESTRICTION_LIFTED, SENDER_RESTRICTION_LIFTED_VERSION),
)


def invitation_sent_event(
    *, invitation_id: UUID, event_id: UUID, sender_id: UUID, invitee_id: UUID, sent_at: datetime
) -> DomainEvent:
    """`invitations.invitation.sent` v1: an in-app invitation was delivered (invitations.md §6.1).
    Never emitted for an undelivered row (BRQ-07 A7, AC9)."""
    return DomainEvent(
        name=INVITATION_SENT,
        version=INVITATION_SENT_VERSION,
        aggregate_id=invitation_id,
        payload={
            "invitation_id": invitation_id,
            "event_id": event_id,
            "sender_id": sender_id,
            "invitee_id": invitee_id,
            "sent_at": sent_at,
        },
    )
