from typing import Final

from app.common.clock import Clock, utc_now
from app.modules.auth.application.dto import UnitOfWork
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.rules.session_retention import ended_session_cutoff

PURGE_BATCH_SIZE: Final = 1000


class PurgeExpiredSessionsUseCase:
    """Job `auth.purge_expired_sessions` (auth.md §7; Decision D-10): delete the sessions whose
    `expires_at` or `revoked_at` is more than 30 days ago. A session that is neither revoked
    nor expired is never matched.

    Deletes in batches and commits each one, so a long purge holds no lock for its whole run;
    a retry continues where the last committed batch stopped. Idempotent.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
        batch_size: int = PURGE_BATCH_SIZE,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self._auth = auth_repository
        self._unit_of_work = unit_of_work
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self) -> int:
        cutoff = ended_session_cutoff(self._clock())
        total = 0
        while True:
            deleted = await self._auth.delete_sessions_ended_before(cutoff, limit=self._batch_size)
            await self._unit_of_work.commit()
            total += deleted
            if deleted < self._batch_size:
                return total
