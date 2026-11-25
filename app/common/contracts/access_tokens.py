"""Access-token port. Owner: auth. Consumers: chats (WebSocket handshake), notifications."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: UUID
    session_id: UUID
    kind: Literal["app", "staff"]
    role: Literal["user", "support", "moderator", "admin", "super_admin"]
    scope: Literal["full", "account_restricted"]  # restricted session of suspended / banned users
    status: Literal["active", "suspended", "banned", "deletion_requested", "deleted"]
    expires_at: datetime


class AccessTokenService(Protocol):
    async def validate(
        self, token: str
    ) -> AccessTokenClaims: ...  # raises TOKEN_EXPIRED / INVALID_TOKEN / SESSION_REVOKED
