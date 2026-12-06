import logging

from app.common.clock import Clock
from app.modules.notifications.domain.interfaces.repositories import StaffPushTokenRepository
from app.modules.notifications.domain.rules.staff_push_tokens import stale_cutoff

logger = logging.getLogger(__name__)


class PurgeStaleStaffPushTokensUseCase:
    """`notifications.purge_stale_staff_push_tokens` (daily; `notifications.md` §7; Decision
    D-35): deletes staff web-push tokens without a new registration for 30 days. Runs in the
    job's transaction; the worker commits."""

    def __init__(self, tokens: StaffPushTokenRepository, clock: Clock) -> None:
        self._tokens = tokens
        self._clock = clock

    async def execute(self) -> int:
        purged = await self._tokens.delete_not_updated_since(stale_cutoff(self._clock()))
        logger.info("staff_push_tokens_purged count=%s", purged)
        return purged
