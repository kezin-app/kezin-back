"""What an `AccountSummary` means for a session: shared by the session port, request validation
and the session use cases."""

from typing import Literal

from app.common.authorization.restriction import RestrictionKind, SessionScope
from app.common.contracts.accounts import AccountSummary
from app.modules.auth.application.dto import AccountRestrictionDto
from app.modules.auth.domain.exceptions import AccountDeletionPendingError, AccountNotAvailableError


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
        appeal_case_id=summary.appeal_decision_id,
    )
