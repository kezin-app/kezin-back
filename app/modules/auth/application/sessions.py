"""Session rules shared by the session port, request validation and the session use cases."""

from collections.abc import Sequence
from datetime import datetime
from typing import Final, Literal
from uuid import UUID

from app.common.authorization.restriction import RestrictionKind, SessionScope
from app.common.contracts.accounts import AccountSummary
from app.common.events.envelope import DomainEvent, EventDefinition
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.dto import AccountRestrictionDto
from app.modules.auth.application.identity_events import IDENTITY_LINKED, PHONE_VERIFIED
from app.modules.auth.domain.entities import AuthSession
from app.modules.auth.domain.exceptions import AccountDeletionPendingError, AccountNotAvailableError
from app.modules.auth.domain.repositories import AuthRepository
from app.modules.auth.domain.services import AccessTokenPayload, SignedAccessToken, TokenService

SESSION_CREATED: Final = "auth.session.created"
SESSION_REVOKED: Final = "auth.session.revoked"

# Events auth emits through the platform outbox (`_events.md`); registered in app/core.
AUTH_EVENTS: Final = (
    EventDefinition(SESSION_CREATED),
    EventDefinition(SESSION_REVOKED),
    EventDefinition(PHONE_VERIFIED),
    EventDefinition(IDENTITY_LINKED),
)


def account_for_session(summary: AccountSummary | None) -> AccountSummary:
    """The account a session is issued or refreshed for; unknown or `deleted` has none."""
    if summary is None or summary.status == "deleted":
        raise AccountNotAvailableError()
    return summary


def session_scope_for(summary: AccountSummary) -> SessionScope:
    """Scope of a session issued or refreshed now (auth-design.md "Tokens and sessions").

    `suspended` / `banned` -> `account_restricted`; `active` -> `full`; `deletion_requested`
    refuses with ACCOUNT_DELETION_PENDING; an unknown or `deleted` account has no session.
    """
    if summary.status == "deleted":
        raise AccountNotAvailableError()
    if summary.status == "deletion_requested":
        raise AccountDeletionPendingError(deletion_due_on=summary.deletion_due_on)
    if summary.status in (RestrictionKind.SUSPENDED, RestrictionKind.BANNED):
        return SessionScope.ACCOUNT_RESTRICTED
    return SessionScope.FULL


def account_restriction_for(summary: AccountSummary) -> AccountRestrictionDto | None:
    """`account_restriction` of a sign-in or refresh response: set for a suspended or banned
    account, None otherwise (auth.yaml `AuthAccountRestriction`, BRQ-01 A19)."""
    if summary.status == RestrictionKind.SUSPENDED:
        status: Literal["suspended", "banned"] = "suspended"
    elif summary.status == RestrictionKind.BANNED:
        status = "banned"
    else:
        return None
    return AccountRestrictionDto(
        status=status,
        blocked_until=summary.status_until,
        status_reason_code=summary.status_reason_code,
        appeal_case_id=summary.status_case_id,
    )


def sign_access_token(
    tokens: TokenService,
    *,
    summary: AccountSummary,
    session_id: UUID,
    kind: str,
    scope: SessionScope,
) -> SignedAccessToken:
    return tokens.create_access_token(
        AccessTokenPayload(
            user_id=summary.user_id,
            session_id=session_id,
            kind=kind,
            role=summary.role,
            scope=scope.value,
            authorization_version=summary.authorization_version,
        )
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


async def revoke_user_sessions(
    repository: AuthRepository,
    outbox: EventOutbox,
    *,
    user_id: UUID,
    session_ids: Sequence[UUID],
    reason: str,
    revoked_by_session_id: UUID | None,
    at: datetime,
) -> list[UUID]:
    """Revoke sessions of one user that are still active and emit `auth.session.revoked` for
    each, in ascending id order, in the caller's transaction. Returns the revoked ids."""
    revoked = await repository.revoke_sessions(
        sorted(session_ids),
        revoked_at=at,
        reason=reason,
        revoked_by_session_id=revoked_by_session_id,
    )
    for session_id in revoked:
        await outbox.emit(
            session_revoked_event(
                user_id=user_id,
                session_id=session_id,
                reason=reason,
                revoked_by_session_id=revoked_by_session_id,
                at=at,
            )
        )
    return revoked
