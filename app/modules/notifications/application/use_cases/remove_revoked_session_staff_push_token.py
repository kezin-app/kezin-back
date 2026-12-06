import logging
from uuid import UUID

from app.modules.notifications.domain.interfaces.repositories import StaffPushTokenRepository
from app.modules.notifications.domain.rules.staff_push_tokens import keeps_staff_push_token

logger = logging.getLogger(__name__)


class RemoveRevokedSessionStaffPushTokenUseCase:
    """`auth.session.revoked` -> the staff web-push token of that session is deleted for every
    reason except `idle_timeout` (sign-out, revocation by a super admin, account disabled; BRQ-13
    A2, R11; Decision D-35). The token survives the idle expiry on purpose, so the 80 % alert
    still reaches the browser. An app session has no staff token: nothing happens. Runs on the
    delivery's session; the worker commits."""

    def __init__(self, tokens: StaffPushTokenRepository) -> None:
        self._tokens = tokens

    async def execute(self, session_id: UUID, reason: str) -> bool:
        """True when a token was deleted."""
        if keeps_staff_push_token(reason):
            return False
        token_id = await self._tokens.delete_for_session(session_id)
        if token_id is None:
            return False
        logger.info(
            "staff_push_token_removed token_id=%s session_id=%s reason=%s",
            token_id,
            session_id,
            reason,
        )
        return True
