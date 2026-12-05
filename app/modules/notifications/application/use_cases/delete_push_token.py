from uuid import UUID

from app.modules.notifications.domain.interfaces.repositories import (
    PushTokenRepository,
    UnitOfWork,
)


class DeletePushTokenUseCase:
    """`notifications_delete_push_token` (BRQ-10 4.7, 4.9).

    Deletes the token of the caller's session and commits. Idempotent: no token is a success.
    Sign-out, revocation and account deletion also remove tokens on the server."""

    def __init__(self, tokens: PushTokenRepository, unit_of_work: UnitOfWork) -> None:
        self._tokens = tokens
        self._unit_of_work = unit_of_work

    async def execute(self, session_id: UUID) -> None:
        if await self._tokens.delete_for_session(session_id):
            await self._unit_of_work.commit()
