"""Account merge port. Owner: users. Consumer: auth (BRQ-01 A12 / AC8).

Until the users epic, users implements it with an interim adapter.
"""

from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class AccountMergeNotAllowed(Exception):
    """ACCOUNT_LINK_NOT_ALLOWED (409)."""


class AccountMergeService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Adds the hold `merge` to the provisional account (status `deleted`) and emits
    `users.user.merged` and `users.user.status_changed`. Raises `AccountMergeNotAllowed`.
    Lock order: `auth_identities` rows (caller) -> both users rows in ascending id order ->
    `user_account_holds` insert.
    """

    async def close_provisional_account(
        self, session: AsyncSession, user_id: UUID, merged_into_user_id: UUID
    ) -> None: ...
