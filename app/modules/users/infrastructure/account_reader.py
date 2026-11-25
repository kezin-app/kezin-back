"""INTERIM (epic 2): users `AccountReader` over the template `users` table (auth-design.md,
user decision 2026-11-25). The users epic replaces it with the reader over account holds."""

from collections.abc import Collection, Mapping, Sequence
from typing import Literal, NoReturn
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import (
    AccountRole,
    AccountStatus,
    AccountSummary,
    NotificationProfile,
    StaffRole,
)
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.infrastructure.sqlalchemy_models import UserModel

ROLE_FROM_TEMPLATE: Mapping[str, AccountRole] = {
    UserRole.USER.value: "user",
    UserRole.ADMIN.value: "admin",
    UserRole.SUPER_ADMIN.value: "super_admin",
}
# Q-E2-4 (decided 2026-11-25): the template status `blocked` is the contract status `banned`.
STATUS_FROM_TEMPLATE: Mapping[str, AccountStatus] = {
    UserStatus.ACTIVE.value: "active",
    UserStatus.BLOCKED.value: "banned",
    UserStatus.DELETION_REQUESTED.value: "deletion_requested",
    UserStatus.DELETED.value: "deleted",
}


def not_in_interim(port_method: str) -> NoReturn:
    raise NotImplementedError(
        f"{port_method} is not implemented by the interim users adapter; "
        "it arrives with the users epic"
    )


def account_summary_from_template(
    user_id: UUID, role: str, status: str, authorization_version: int
) -> AccountSummary:
    """Maps a template `users` row to the contract summary (auth-design.md interim table)."""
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


_SUMMARY_COLUMNS = (UserModel.id, UserModel.role, UserModel.status, UserModel.authorization_version)


class InterimAccountReader:
    """INTERIM (epic 2): `AccountReader` over the template `users` table.

    Implements `get_account_summary` and `get_account_summaries` only. The users epic replaces
    it with the reader that derives the status from account holds (AD-10) and fills
    `status_until`, `status_reason_code`, `status_case_id` and `deletion_due_on`.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        return (await self.get_account_summaries([user_id])).get(user_id)

    async def get_account_summaries(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, AccountSummary]:
        if not user_ids:
            return {}
        rows = await self._session.execute(
            select(*_SUMMARY_COLUMNS).where(UserModel.id.in_(set(user_ids)))
        )
        return {
            row.id: account_summary_from_template(
                row.id, row.role, row.status, row.authorization_version
            )
            for row in rows
        }

    async def get_languages(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, Literal["ru", "kk", "en"]]:
        not_in_interim("AccountReader.get_languages")

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        not_in_interim("AccountReader.get_notification_profiles")

    async def list_active_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        not_in_interim("AccountReader.list_active_user_ids")

    async def list_staff_user_ids(self, roles: Collection[StaffRole]) -> Sequence[UUID]:
        not_in_interim("AccountReader.list_staff_user_ids")

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        not_in_interim("AccountReader.filter_erased")
