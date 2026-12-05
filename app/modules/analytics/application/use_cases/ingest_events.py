from collections.abc import Sequence

from app.common.clock import Clock, utc_now
from app.modules.analytics.domain.entities import CounterOccurrence
from app.modules.analytics.domain.enums import CounterPlatform
from app.modules.analytics.domain.interfaces.repositories import (
    DailyCounterRepository,
    UnitOfWork,
)
from app.modules.analytics.domain.rules.ingest_batch import aggregate_batch


class IngestEventsUseCase:
    """`analytics_ingest_events` (analytics.yaml; BRQ-14 S4 steps 1-4, R10, A10, AC10-AC13).

    Validates the whole batch before any write, then adds the summed counts to the daily
    counters in sorted key order in one transaction. Nothing but the sums is kept: no hour, no
    address, no header value other than platform and app version.
    """

    def __init__(
        self,
        counters: DailyCounterRepository,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._counters = counters
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        items: Sequence[CounterOccurrence],
        *,
        platform: CounterPlatform | None,
        app_version: str | None,
    ) -> None:
        now = self._clock()
        increments = aggregate_batch(items, platform=platform, app_version=app_version, now=now)
        # One upsert per key in sorted order: concurrent batches lock rows in the same order.
        for increment in increments:
            await self._counters.add(increment.key, increment.count, now=now)
        await self._unit_of_work.commit()
