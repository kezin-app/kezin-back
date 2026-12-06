import logging
from uuid import UUID

from app.modules.notifications.domain.interfaces.repositories import StaffPushTokenRepository

logger = logging.getLogger(__name__)


class RemoveDeletedUserStaffPushTokensUseCase:
    """`users.user.deleted` -> every staff web-push token of the account is deleted (Decision
    D-35). Runs on the delivery's session; the worker commits."""

    def __init__(self, tokens: StaffPushTokenRepository) -> None:
        self._tokens = tokens

    async def execute(self, user_id: UUID) -> int:
        removed = await self._tokens.delete_for_user(user_id)
        if removed:
            logger.info("staff_push_tokens_removed user_id=%s count=%s", user_id, removed)
        return removed
