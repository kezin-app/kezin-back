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


def sender_restriction_applied_event(
    *,
    cooldown_id: UUID,
    decision_id: UUID,
    user_id: UUID,
    source: str,
    until: datetime,
    applied_at: datetime,
) -> DomainEvent:
    """`invitations.sender_restriction.applied` v1 (informational): the projection row was
    created from a reports event."""
    return DomainEvent(
        name=SENDER_RESTRICTION_APPLIED,
        version=SENDER_RESTRICTION_APPLIED_VERSION,
        aggregate_id=cooldown_id,
        payload={
            "cooldown_id": cooldown_id,
            "decision_id": decision_id,
            "user_id": user_id,
            "source": source,
            "until": until,
            "applied_at": applied_at,
        },
    )


def sender_restriction_lifted_event(
    *,
    cooldown_id: UUID,
    decision_id: UUID,
    user_id: UUID,
    lift_reason: str,
    lifted_at: datetime,
) -> DomainEvent:
    """`invitations.sender_restriction.lifted` v2 (informational): the projection row ended."""
    return DomainEvent(
        name=SENDER_RESTRICTION_LIFTED,
        version=SENDER_RESTRICTION_LIFTED_VERSION,
        aggregate_id=cooldown_id,
        payload={
            "cooldown_id": cooldown_id,
            "decision_id": decision_id,
            "user_id": user_id,
            "lift_reason": lift_reason,
            "lifted_at": lifted_at,
        },
    )
