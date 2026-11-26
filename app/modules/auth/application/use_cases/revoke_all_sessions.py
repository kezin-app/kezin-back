from typing import Literal
from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.operations.revoke_account_sessions_operation import (
    revoke_account_sessions,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class RevokeAllSessionsUseCase:
    """`SessionService.revoke_all_sessions` (`app/common/contracts/sessions.py`): works in the
    caller's transaction and never commits.

    Locks the user's active sessions in ascending id order, revokes them with the given reason
    and emits `auth.session.revoked` per session; an unknown user revokes 0. A revocation
    tombstone is written for each revoked session right away (the cache TTL), so no request can
    cache it as active again. If the caller then rolls back, the sessions answer SESSION_REVOKED
    until the tombstone expires (fail closed).
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        outbox: EventOutbox,
        access_state_store: AccessStateStore,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._outbox = outbox
        self._access_state = access_state_store
        self._clock = clock

    async def execute(
        self, user_id: UUID, reason: Literal["account_status", "account_linked"]
    ) -> int:
        session_ids = await self._auth.lock_active_session_ids(user_id)
        revoked = await revoke_account_sessions(
            self._auth,
            self._outbox,
            user_id=user_id,
            session_ids=session_ids,
            reason=reason,
            revoked_by_session_id=None,
            at=self._clock(),
        )
        await self._access_state.mark_sessions_revoked(revoked)
        return len(revoked)
