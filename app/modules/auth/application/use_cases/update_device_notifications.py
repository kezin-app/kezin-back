from uuid import UUID

from app.modules.auth.application.dto import DeviceNotifications
from app.modules.auth.domain.exceptions import (
    ForbiddenSessionError,
    SessionNotFoundError,
    SessionRevokedError,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class UpdateDeviceNotificationsUseCase:
    """Template `PATCH /v1/auth/device/notifications` (removed in story 9).

    Sessions moved to `auth_sessions`, which keeps no push token: push tokens are owned by the
    notifications module (auth.md §1). The route still checks that the current session is the
    user's and active, and stores nothing.
    """

    def __init__(self, auth_repository: AuthRepository) -> None:
        self._auth = auth_repository

    async def execute(self, user_id: UUID, session_id: UUID, body: DeviceNotifications) -> None:
        if body.push_provider is None and body.push_token is None:
            return
        row = await self._auth.get_session(session_id)
        if row is None:
            raise SessionNotFoundError()
        if row.user_id != user_id:
            raise ForbiddenSessionError()
        if row.revoked_at is not None:
            raise SessionRevokedError()
