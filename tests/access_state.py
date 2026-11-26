from collections.abc import Iterable
from uuid import UUID

from app.common.authorization.entities import CachedAccessState, CachedSessionState
from app.common.contracts.accounts import AccountSummary


class AccessStateStoreSpy:
    """In-memory `AccessStateStore` that records every write."""

    def __init__(self) -> None:
        self.versions_by_user: dict[UUID, int] = {}
        self.sessions: dict[UUID, CachedSessionState] = {}
        self.accounts: dict[tuple[UUID, int], AccountSummary] = {}
        self.versions: list[tuple[UUID, int]] = []
        self.forgotten_sessions: list[UUID] = []
        self.revoked_sessions: set[UUID] = set()
        self.marked_revoked: list[UUID] = []
        self.reads: int = 0

    async def get(
        self, user_id: UUID, session_id: UUID, authorization_version: int
    ) -> CachedAccessState:
        self.reads += 1
        return CachedAccessState(
            self.versions_by_user.get(user_id),
            self.sessions.get(session_id),
            self.accounts.get((user_id, authorization_version)),
            session_id in self.revoked_sessions,
        )

    async def cache_session(self, session_id: UUID, state: CachedSessionState) -> None:
        # SET NX: never replaces a cached state or a tombstone.
        if session_id not in self.sessions and session_id not in self.revoked_sessions:
            self.sessions[session_id] = state

    async def mark_sessions_revoked(self, session_ids: Iterable[UUID]) -> None:
        for session_id in session_ids:
            self.marked_revoked.append(session_id)
            self.sessions.pop(session_id, None)
            self.revoked_sessions.add(session_id)

    async def cache_account(self, summary: AccountSummary) -> None:
        self._raise_version(summary.user_id, summary.authorization_version)
        self.accounts[(summary.user_id, summary.authorization_version)] = summary

    async def set_authorization_version(self, user_id: UUID, version: int) -> None:
        self.versions.append((user_id, version))
        self._raise_version(user_id, version)

    async def forget_sessions(self, session_ids: Iterable[UUID]) -> None:
        for session_id in session_ids:
            self.forgotten_sessions.append(session_id)
            # Like the Redis store: a revocation tombstone is never forgotten.
            self.sessions.pop(session_id, None)

    def _raise_version(self, user_id: UUID, version: int) -> None:
        self.versions_by_user[user_id] = max(version, self.versions_by_user.get(user_id, 0))
