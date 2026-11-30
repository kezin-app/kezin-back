"""Events auth emits through the platform outbox (`_events.md`; BRQ-01 S4.3, A12); registered
in app/core."""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.auth_events import (
    AUTH_STAFF_EVENTS,
    STAFF_LOCKED,
    STAFF_LOCKED_VERSION,
    STAFF_SIGNED_IN,
    STAFF_SIGNED_IN_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.auth.domain.entities import AuthSession

SESSION_CREATED: Final = "auth.session.created"
SESSION_REVOKED: Final = "auth.session.revoked"
PHONE_VERIFIED: Final = "auth.phone.verified"
IDENTITY_LINKED: Final = "auth.identity.linked"

AUTH_EVENTS: Final = (
    EventDefinition(SESSION_CREATED),
    EventDefinition(SESSION_REVOKED),
    EventDefinition(PHONE_VERIFIED),
    EventDefinition(IDENTITY_LINKED),
    *AUTH_STAFF_EVENTS,
)


def session_created_event(session: AuthSession) -> DomainEvent:
    return DomainEvent(
        name=SESSION_CREATED,
        aggregate_id=session.id,
        payload={
            "user_id": session.user_id,
            "session_id": session.id,
            "kind": session.kind,
            "platform": session.platform,
            "scope": session.scope,
            "created_at": session.created_at,
        },
    )


def session_revoked_event(
    *,
    user_id: UUID,
    session_id: UUID,
    reason: str,
    revoked_by_session_id: UUID | None,
    at: datetime,
) -> DomainEvent:
    return DomainEvent(
        name=SESSION_REVOKED,
        aggregate_id=session_id,
        payload={
            "user_id": user_id,
            "session_id": session_id,
            "revoked_by_session_id": revoked_by_session_id,
            "reason": reason,
            "at": at,
        },
    )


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


def staff_signed_in_event(
    *, user_id: UUID, session_id: UUID, is_emergency: bool, at: datetime
) -> DomainEvent:
    """`auth.staff.signed_in` v1: a staff e-mail and password sign-in succeeded (Decision D-32)."""
    return DomainEvent(
        name=STAFF_SIGNED_IN,
        version=STAFF_SIGNED_IN_VERSION,
        aggregate_id=user_id,
        payload={
            "user_id": user_id,
            "session_id": session_id,
            "is_emergency": is_emergency,
            "at": at,
        },
    )


def staff_locked_event(*, user_id: UUID, locked_until: datetime, at: datetime) -> DomainEvent:
    """`auth.staff.locked` v1: the fifth failed staff sign-in locked the account."""
    return DomainEvent(
        name=STAFF_LOCKED,
        version=STAFF_LOCKED_VERSION,
        aggregate_id=user_id,
        payload={"user_id": user_id, "locked_until": locked_until, "at": at},
    )
