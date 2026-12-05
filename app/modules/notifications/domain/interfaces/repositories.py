from collections.abc import Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.notifications.domain.entities import SettingSwitch, StoredPushToken
from app.modules.notifications.domain.enums import NotificationType, PushPermission, PushPlatform


class SettingRepository(Protocol):
    """`notification_settings` on one SQLAlchemy session; never commits."""

    async def list_switches(self, user_id: UUID) -> list[SettingSwitch]: ...

    async def save_switches(
        self, user_id: UUID, switches: Mapping[NotificationType, bool], *, updated_at: datetime
    ) -> None:
        """Insert or overwrite one row per optional type in `switches`."""
        ...


class PushTokenRepository(Protocol):
    """`notification_push_tokens` on one SQLAlchemy session; never commits. Never reads or
    returns the token value."""

    async def save_for_session(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        platform: PushPlatform,
        language: str,
        permission: PushPermission,
        token_ciphertext: bytes,
        token_hash: str,
        now: datetime,
    ) -> StoredPushToken:
        """Upsert the session's single token. A row of another session (and so possibly of
        another user) holding the same `token_hash` is deleted first: the token moves to this
        session."""
        ...

    async def delete_for_session(self, session_id: UUID) -> bool:
        """Delete the session's token; False when there was none."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
