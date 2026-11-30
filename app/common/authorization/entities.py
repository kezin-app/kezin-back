from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.authorization.enums import StaffRole, UserRole
from app.common.authorization.restriction import SessionRestriction, SessionScope
from app.common.contracts.accounts import AccountSummary


@dataclass(frozen=True, slots=True)
class CurrentPrincipal:
    """A validated access token of a live session and its account state.

    `restriction` is set when the session is restricted: the account is suspended or banned,
    or the token scope is `account_restricted` (AD-18, D-1).
    """

    user_id: UUID
    session_id: UUID
    role: UserRole
    authorization_version: int
    scope: SessionScope = SessionScope.FULL
    restriction: SessionRestriction | None = None

    def __post_init__(self) -> None:
        if self.scope is SessionScope.ACCOUNT_RESTRICTED and self.restriction is None:
            raise ValueError("a session with scope account_restricted requires a restriction")

    @property
    def is_restricted(self) -> bool:
        """Whether the session may reach only `RestrictedSessionAllowed` routes."""
        return self.restriction is not None


@dataclass(frozen=True, slots=True)
class StaffPrincipal:
    """A validated staff access token (`kind = staff`) of a live, non-idle session whose account
    has a staff role and is not restricted. Every authenticated request has recorded activity."""

    user_id: UUID
    session_id: UUID
    role: StaffRole
    authorization_version: int


@dataclass(frozen=True, slots=True)
class CachedSessionState:
    """Session state of `auth_sessions` as cached in Redis for request validation."""

    user_id: UUID
    kind: str
    expires_at: datetime
    revoked: bool


@dataclass(frozen=True, slots=True)
class CachedAccessState:
    """One read of the access-state cache for a token.

    `current_version` is the newest `authorization_version` written for the user (None when
    unknown); `session` and `account` are None on a cache miss. `account` is cached under the
    token's `ver`. `session_revoked` is True when a revocation tombstone holds the session key.
    """

    current_version: int | None
    session: CachedSessionState | None
    account: AccountSummary | None
    session_revoked: bool = False
