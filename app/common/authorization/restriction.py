"""Restricted-session decision (AD-18, decision D-1).

The input is the validated session scope (access token claim `scope`) and the account status
from `AccountSummary` (users), read per request through the Redis-cached `AccountReader`. Access
tokens carry no restriction claims (user decision 2026-11-25).
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class SessionScope(StrEnum):
    """Value of the access token `scope` claim and of `auth_sessions.scope`."""

    FULL = "full"
    ACCOUNT_RESTRICTED = "account_restricted"


class RestrictionKind(StrEnum):
    """Account statuses that restrict a session (`AccountSummary.status`)."""

    SUSPENDED = "suspended"
    BANNED = "banned"


class RestrictionDefect(StrEnum):
    """Why a restricted session has no restricting account status; the gate treats it as a ban."""

    STATUS_NOT_RESTRICTED = "restricted_scope_without_restricted_status"


@dataclass(frozen=True, slots=True)
class SessionRestriction:
    """Why a session is restricted: the account status and its details from `AccountSummary`.

    `kind` is None when the token scope is `account_restricted` but the account status no longer
    restricts it (the session keeps its scope until the next refresh); the gate answers it as a
    ban and names the defect (fail closed).
    """

    kind: RestrictionKind | None
    blocked_until: datetime | None = None
    status_reason_code: str | None = None
    appeal_case_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class RestrictedSessionRejection:
    """Why a default route refuses a restricted session."""

    kind: RestrictionKind
    blocked_until: datetime | None
    status_reason_code: str | None
    appeal_case_id: UUID | None
    defect: RestrictionDefect | None


def session_restriction(
    *,
    scope: SessionScope,
    status: str,
    status_until: datetime | None,
    status_reason_code: str | None,
    appeal_decision_id: UUID | None,
) -> SessionRestriction | None:
    """The restriction of a validated session, or None when it is unrestricted.

    A `suspended` or `banned` status restricts the session whatever its scope (a full-scope
    token issued before the ban); a scope of `account_restricted` restricts it whatever the
    status. On a mismatch the status decides the kind (fail closed).
    """
    if status in (RestrictionKind.SUSPENDED, RestrictionKind.BANNED):
        return SessionRestriction(
            kind=RestrictionKind(status),
            blocked_until=status_until,
            status_reason_code=status_reason_code,
            appeal_case_id=appeal_decision_id,
        )
    if scope is SessionScope.ACCOUNT_RESTRICTED:
        return SessionRestriction(kind=None)
    return None


def restricted_session_rejection(
    restriction: SessionRestriction | None,
) -> RestrictedSessionRejection | None:
    """Gate decision of a route that does not allow restricted sessions (AD-18, fail closed).

    `None` means the session is unrestricted and the request may proceed.
    """
    if restriction is None:
        return None
    if restriction.kind is not None:
        return RestrictedSessionRejection(
            restriction.kind,
            restriction.blocked_until,
            restriction.status_reason_code,
            restriction.appeal_case_id,
            None,
        )
    return RestrictedSessionRejection(
        RestrictionKind.BANNED,
        restriction.blocked_until,
        restriction.status_reason_code,
        restriction.appeal_case_id,
        RestrictionDefect.STATUS_NOT_RESTRICTED,
    )
