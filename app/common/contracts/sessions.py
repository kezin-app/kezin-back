"""Session port. Owner: auth. Consumer: users (first session, account merge, deletion hold)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class SessionDevice:
    platform: Literal["ios", "android", "web"]
    device_label: str | None
    app_version: str | None


@dataclass(frozen=True)
class IssuedTokens:
    access_token: str
    refresh_token: str
    access_expires_at: datetime
    refresh_expires_at: datetime
    session_scope: Literal["full", "account_restricted"]


class SessionService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Raises nothing (an unknown user_id revokes 0 sessions). Lock order: users row (caller) ->
    the user's `auth_sessions` rows in ascending id order. Emits `auth.session.created` (issue)
    and `auth.session.revoked` per session (revoke) in the caller's transaction.
    """

    async def issue_session(
        self, session: AsyncSession, user_id: UUID, device: SessionDevice
    ) -> IssuedTokens: ...

    async def revoke_all_sessions(
        self,
        session: AsyncSession,
        user_id: UUID,
        reason: Literal["account_status", "account_linked"],
    ) -> int: ...
