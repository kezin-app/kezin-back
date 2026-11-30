from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.operations.revoke_account_sessions_operation import (
    revoke_account_sessions,
)
from app.modules.auth.domain.enums import RevokeReason
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork


class SignOutStaffUseCase:
    """`admin_auth_sign_out` (auth.yaml; BRQ-13 A16; Decision D-8).

    Revokes the caller's current staff session (`sign_out`, no revoking session) and emits
    `auth.session.revoked` in the same transaction; the tombstone is written before the commit
    (fail closed), so the access token answers SESSION_REVOKED from the next request on. The
    session id comes from a validated `kind = staff` token, so no `app` session can be reached.
    A session that is revoked already (a concurrent sign-out or revocation) is a success: the
    outcome the caller asked for holds. Write order: the session row update (one UPDATE by id, no
    other lock), the outbox event, the tombstone, then the commit. The clock is read once.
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

    async def execute(self, user_id: UUID, session_id: UUID) -> None:
        now = self._clock()
        try:
            revoked = await revoke_account_sessions(
                self._auth,
                self._outbox,
                user_id=user_id,
                session_ids=[session_id],
                reason=RevokeReason.SIGN_OUT.value,
                revoked_by_session_id=None,
                at=now,
            )
            await self._access_state.mark_sessions_revoked(revoked)
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
