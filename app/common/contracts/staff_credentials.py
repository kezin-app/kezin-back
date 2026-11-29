"""Staff credential ports. Owner: auth. Consumers: users (staff accounts), notifications
(staff e-mail addresses).

Until the auth staff stories (epic 13) bind them, no implementation exists.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class StaffSetupInvite:
    setup_token: str
    expires_at: datetime


class StaffEmailTaken(Exception):  # ADMIN_STAFF_EMAIL_TAKEN (409)
    pass


class StaffCredentialsNotFound(Exception):  # ADMIN_STAFF_NOT_FOUND (404), DEC-C4
    pass


class StaffCredentialService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Raises `StaffEmailTaken`, `StaffCredentialsNotFound`. Lock order: users row (caller) ->
    `auth_staff_credentials` row -> the user's `auth_sessions` rows (ascending id). Emits
    `auth.session.revoked` per revoked session.
    """

    async def create_credentials(
        self, session: AsyncSession, user_id: UUID, email: str, is_emergency: bool
    ) -> StaffSetupInvite: ...

    async def reissue_setup_link(
        self, session: AsyncSession, user_id: UUID
    ) -> StaffSetupInvite: ...  # clears the password, voids earlier links and the lock, revokes sessions (Decision D-33)

    async def revoke_staff_sessions(self, session: AsyncSession, user_id: UUID) -> int: ...

    async def disable(
        self, session: AsyncSession, user_id: UUID
    ) -> None: ...  # sets auth_staff_credentials.disabled_at, revokes sessions

    async def enable(self, session: AsyncSession, user_id: UUID) -> None: ...


@dataclass(frozen=True)
class StaffAccountState:
    email: str
    account_state: Literal["invited", "active", "locked", "disabled"]
    is_emergency: bool
    last_sign_in_at: datetime | None


class StaffCredentialReader(Protocol):
    async def get_staff_accounts(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, StaffAccountState]: ...
