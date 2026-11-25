"""Identity events auth emits through the platform outbox (`_events.md`; BRQ-01 S4.3, A12)."""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.events.envelope import DomainEvent

PHONE_VERIFIED: Final = "auth.phone.verified"
IDENTITY_LINKED: Final = "auth.identity.linked"


def phone_verified_event(*, user_id: UUID, verified_at: datetime) -> DomainEvent:
    """`auth.phone.verified` v1: a phone was attached to an Apple / Google account."""
    return DomainEvent(
        name=PHONE_VERIFIED,
        aggregate_id=user_id,
        payload={"user_id": user_id, "verified_at": verified_at},
    )


def identity_linked_event(
    *, user_id: UUID, provider: str, from_user_id: UUID, linked_at: datetime
) -> DomainEvent:
    """`auth.identity.linked` v1: the provider identity of `from_user_id` now belongs to
    `user_id` (account A)."""
    return DomainEvent(
        name=IDENTITY_LINKED,
        aggregate_id=user_id,
        payload={
            "user_id": user_id,
            "provider": provider,
            "from_user_id": from_user_id,
            "linked_at": linked_at,
        },
    )
