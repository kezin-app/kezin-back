import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.reports.domain.events import case_purged_event
from app.modules.reports.domain.interfaces.repositories import RetentionRepository

logger = logging.getLogger(__name__)

BATCH_SIZE = 200
MAX_BATCHES = 20


@dataclass(frozen=True)
class PurgeRetainedCasesResult:
    purged: int


class PurgeRetainedCasesUseCase:
    """`reports.purge_retained_cases` (reports.md §7; BRQ-11 R9; BRQ-13 A9, A11; D-E10-4).

    Deletes closed cases whose `retention_until` passed, with their history, evidence links and
    snapshots, and emits `reports.case.purged` with the case ids and the images media can delete.
    Open cases and cases with a police report are never purged (the legal-hold port is an open
    question, Q-E10-1). The list is re-checked under the row locks inside `purge`. One clock
    reading; a batch is a transaction step, a rerun finds nothing left.
    """

    def __init__(
        self,
        retention: RetentionRepository,
        outbox: EventOutbox,
        session: AsyncSession,
        clock: Clock = utc_now,
    ) -> None:
        self._retention = retention
        self._outbox = outbox
        self._session = session
        self._clock = clock

    async def execute(self) -> PurgeRetainedCasesResult:
        now = self._clock()
        purged = 0
        for _ in range(MAX_BATCHES):
            ids = await self._retention.list_purgeable(now, BATCH_SIZE)
            if not ids:
                break
            batch = await self._retention.purge(ids)
            if not batch.case_ids:
                break
            await self._outbox.emit(
                case_purged_event(case_ids=batch.case_ids, media_ids=batch.media_ids, purged_at=now)
            )
            purged += len(batch.case_ids)
        if purged:
            logger.info("reports_cases_purged purged=%s", purged)
        return PurgeRetainedCasesResult(purged)
