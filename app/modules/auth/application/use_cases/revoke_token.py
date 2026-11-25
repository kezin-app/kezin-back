from datetime import UTC, datetime
from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.dto import MessageResultDto, UnitOfWork
from app.modules.auth.application.sessions import revoke_user_sessions
from app.modules.auth.domain.enums import RevokeReason
from app.modules.auth.domain.exceptions import (
    ForbiddenSessionError,
    SessionAlreadyRevokedError,
    SessionNotFoundError,
)
from app.modules.auth.domain.repositories import AuthRepository


class RevokeTokenUseCase:
    """Template revocation of one of the user's sessions (replaced in story 3)."""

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

    async def execute(self, user_id: UUID, session_id: UUID) -> MessageResultDto:
        try:
            row = await self._auth.get_session(session_id)
            if row is None:
                raise SessionNotFoundError()
            if row.user_id != user_id:
                raise ForbiddenSessionError()
            revoked = await revoke_user_sessions(
                self._auth,
                self._outbox,
                user_id=user_id,
                session_ids=[session_id],
                reason=RevokeReason.REVOKED_BY_USER.value,
                revoked_by_session_id=None,
                at=datetime.now(UTC),
            )
            if not revoked:
                raise SessionAlreadyRevokedError()
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        await self._access_state.mark_sessions_revoked([session_id])
        return MessageResultDto(message_code="session_deleted")
