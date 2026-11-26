from collections.abc import Iterable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.common.authorization.entities import (
    AuthorizationIdentity,
    CachedAccessState,
    CachedSessionState,
)
from app.common.authorization.enums import UserRole
from app.common.contracts.accounts import AccountSummary


class AuthorizationIdentityRepository(Protocol):
    async def get_by_email(self, email: str) -> AuthorizationIdentity | None: ...

    async def get_by_id(self, user_id: UUID) -> AuthorizationIdentity | None: ...

    async def get_or_create(
        self, email: str, now: datetime, role: UserRole
    ) -> AuthorizationIdentity: ...

    async def set_verified(self, user_id: UUID, value: bool) -> None: ...


class AccessStateStore(Protocol):
    """Redis cache of what request validation reads (Q-E2-8: 60 seconds).

    A Redis error raises `DependencyUnavailableError` and malformed data raises
    `InvalidDependencyStateError`; neither is ever reported as a miss (template-foundation.mdc).
    """

    async def get(
        self, user_id: UUID, session_id: UUID, authorization_version: int
    ) -> CachedAccessState: ...

    async def cache_session(self, session_id: UUID, state: CachedSessionState) -> None:
        """Read-through write: only when the key is absent, so it never replaces a tombstone."""
        ...

    async def cache_account(self, summary: AccountSummary) -> None: ...

    async def set_authorization_version(self, user_id: UUID, version: int) -> None: ...

    async def mark_sessions_revoked(self, session_ids: Iterable[UUID]) -> None:
        """Write a revocation tombstone per session for the cache TTL (replaces any state)."""
        ...

    async def forget_sessions(self, session_ids: Iterable[UUID]) -> None:
        """Drop the cached state of still-active sessions (refresh rotation). A revocation
        tombstone is never removed, so a revocation that commits after the refresh stays visible."""
        ...
