from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.operations.revoke_account_sessions_operation import (
    revoke_account_sessions,
)
from app.modules.auth.domain.enums import RevokeReason, SessionKind
from app.modules.auth.domain.exceptions import SessionNotFoundError
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork


class RevokeSessionUseCase:
    """`auth_revoke_session` (auth.yaml; BRQ-01 A19; BRQ-10 N13). Allowed in a restricted
    session.

    Ends one active session of the caller: another session gets `revoked_by_user` with the
    current session as `revoked_by_session_id`; the current session equals sign-out on this
    device (`sign_out`, no revoking session). An unknown id, another user's session, a
    non-`app` session and a session that is no longer active (revoked or expired, so not in
    the sessions list) are SESSION_NOT_FOUND.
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

    async def execute(self, user_id: UUID, current_session_id: UUID, session_id: UUID) -> None:
        try:
            now = self._clock()
            target = await self._auth.get_session(session_id)
            if (
                target is None
                or target.user_id != user_id
                or target.kind != SessionKind.APP
                or target.revoked_at is not None
                or target.expires_at <= now
            ):
                raise SessionNotFoundError()
            if session_id == current_session_id:
                reason = RevokeReason.SIGN_OUT.value
                revoked_by_session_id: UUID | None = None
            else:
                reason = RevokeReason.REVOKED_BY_USER.value
                revoked_by_session_id = current_session_id
            revoked = await revoke_account_sessions(
                self._auth,
                self._outbox,
                user_id=user_id,
                session_ids=[session_id],
                reason=reason,
                revoked_by_session_id=revoked_by_session_id,
                at=now,
            )
            if not revoked:
                # Revoked concurrently between the read and the update.
                raise SessionNotFoundError()
            await self._access_state.mark_sessions_revoked(revoked)
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
