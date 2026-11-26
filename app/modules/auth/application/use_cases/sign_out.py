from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.dto import SignOutScope
from app.modules.auth.application.operations.revoke_account_sessions_operation import (
    revoke_account_sessions,
)
from app.modules.auth.domain.enums import RevokeReason
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork


class SignOutUseCase:
    """`auth_sign_out` (auth.yaml; BRQ-01 A19; BRQ-10 N13). Allowed in a restricted session.

    `this_device` revokes the current session (`sign_out`, no revoking session).
    `all_devices` locks every active `app` session of the user (not revoked, not expired) in ascending id order and revokes them
    all (`sign_out`, `revoked_by_session_id` = the current session). Every revoked session emits
    `auth.session.revoked` in the same transaction and gets a revocation tombstone, so its
    device answers SESSION_REVOKED from the next request on.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        outbox: EventOutbox,
        access_state_store: AccessStateStore,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._outbox = outbox
        self._access_state = access_state_store
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, session_id: UUID, scope: SignOutScope) -> None:
        now = self._clock()
        try:
            if scope == "all_devices":
                session_ids = await self._auth.lock_active_app_session_ids(user_id, now=now)
                revoked_by_session_id: UUID | None = session_id
            else:
                session_ids = [session_id]
                revoked_by_session_id = None
            revoked = await revoke_account_sessions(
                self._auth,
                self._outbox,
                user_id=user_id,
                session_ids=session_ids,
                reason=RevokeReason.SIGN_OUT.value,
                revoked_by_session_id=revoked_by_session_id,
                at=now,
            )
            # Tombstones before the commit (fail closed), as in `SessionService`.
            await self._access_state.mark_sessions_revoked(revoked)
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
