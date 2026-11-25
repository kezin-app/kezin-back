from datetime import UTC, datetime
from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.dto import MessageResultDto, UnitOfWork
from app.modules.auth.application.sessions import revoke_user_sessions
from app.modules.auth.domain.enums import RevokeReason
from app.modules.auth.domain.repositories import AuthRepository


class RevokeAllTokensUseCase:
    """Template sign-out on every device (replaced by `auth_sign_out` in story 3)."""

    def __init__(
        self,
        auth_repository: AuthRepository,
        outbox: EventOutbox,
        access_state_store: AccessStateStore,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._auth = auth_repository
        self._outbox = outbox
        self._access_state = access_state_store
        self._unit_of_work = unit_of_work

    async def execute(self, user_id: UUID) -> MessageResultDto:
        try:
            session_ids = await self._auth.lock_active_session_ids(user_id)
            revoked = await revoke_user_sessions(
                self._auth,
                self._outbox,
                user_id=user_id,
                session_ids=session_ids,
                reason=RevokeReason.SIGN_OUT.value,
                revoked_by_session_id=None,
                at=datetime.now(UTC),
            )
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        await self._access_state.mark_sessions_revoked(revoked)
        return MessageResultDto(message_code="all_sessions_deleted")
