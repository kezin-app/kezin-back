from typing import Final

from app.common.clock import Clock, utc_now
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.rules.session_retention import ended_session_cutoff

PURGE_BATCH_SIZE: Final = 1000


class PurgeExpiredSessionsUseCase:
    """Job `auth.purge_expired_sessions` (auth.md §7; Decision D-10): delete the sessions whose
    `expires_at` or `revoked_at` is more than 30 days ago. A session that is neither revoked
    nor expired is never matched.

    Deletes in batches of bounded statements until a batch comes back short. Rows another
    transaction holds are skipped and taken by the next run. Runs in the worker's
    transaction, which commits; idempotent.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        *,
        clock: Clock = utc_now,
        batch_size: int = PURGE_BATCH_SIZE,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self._auth = auth_repository
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self) -> int:
        cutoff = ended_session_cutoff(self._clock())
        total = 0
        while True:
            deleted = await self._auth.delete_sessions_ended_before(cutoff, limit=self._batch_size)
            total += deleted
            if deleted < self._batch_size:
                return total
