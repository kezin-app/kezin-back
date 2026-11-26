"""INTERIM (epic 2): the `users` row as the contract `AccountSummary` (auth-design.md, user
decision 2026-11-25). The users columns hold the contract role and status values since the
users schema (story 3-1, retro B-1); the users epic replaces this mapper with the reader over
the derived status columns."""

from collections.abc import Mapping
from uuid import UUID

from app.common.contracts.accounts import AccountRole, AccountStatus, AccountSummary
from app.modules.users.domain.enums import UserRole, UserStatus

ROLE_FROM_TEMPLATE: Mapping[str, AccountRole] = {
    UserRole.USER.value: "user",
    UserRole.SUPPORT.value: "support",
    UserRole.MODERATOR.value: "moderator",
    UserRole.ADMIN.value: "admin",
    UserRole.SUPER_ADMIN.value: "super_admin",
}
STATUS_FROM_TEMPLATE: Mapping[str, AccountStatus] = {
    UserStatus.ACTIVE.value: "active",
    UserStatus.SUSPENDED.value: "suspended",
    UserStatus.BANNED.value: "banned",
    UserStatus.DELETION_REQUESTED.value: "deletion_requested",
    UserStatus.DELETED.value: "deleted",
}


def account_summary_from_template(
    user_id: UUID, role: str, status: str, authorization_version: int
) -> AccountSummary:
    """Maps a `users` row to the contract summary (auth-design.md interim table)."""
    return AccountSummary(
        user_id=user_id,
        role=ROLE_FROM_TEMPLATE[role],
        status=STATUS_FROM_TEMPLATE[status],
        status_until=None,
        status_reason_code=None,
        status_case_id=None,
        deletion_due_on=None,
        authorization_version=authorization_version,
    )
