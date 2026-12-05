from typing import Final

from app.common.clock import Clock, utc_now
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository
from app.modules.requests.domain.rules.retention import completed_after

PURGE_BATCH: Final = 500


class PurgeCompletedRequestsUseCase:
    """Deletes the rows completed more than 12 months ago, with their timeline (BRQ-02 R13;
    BRQ-11 R9; requests-design.md §Lifecycle). Reads the clock once; deletes in batches until a
    batch comes back short. A second run changes nothing. The list already hides these rows at
    read time, so retention does not depend on when the job runs."""

    def __init__(
        self,
        projection: RequestProjectionRepository,
        *,
        clock: Clock = utc_now,
        batch: int = PURGE_BATCH,
    ) -> None:
        self._projection = projection
        self._clock = clock
        self._batch = batch

    async def execute(self) -> int:
        before = completed_after(self._clock())
        purged = 0
        while True:
            deleted = await self._projection.purge_completed(before, limit=self._batch)
            purged += deleted
            if deleted < self._batch:
                return purged
