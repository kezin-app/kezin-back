from datetime import datetime
from uuid import UUID

from app.modules.analytics.application.operations.recompute_weeks_operation import (
    recompute_weeks,
)
from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    WeeklyMetricRepository,
)


class DropEventMetricsUseCase:
    """`events.event.cancelled` → delete the event's metrics row and recompute the week it
    belonged to (BRQ-06 A9: a cancelled event is not counted)."""

    def __init__(
        self, event_metrics: EventMetricRepository, weekly_metrics: WeeklyMetricRepository
    ) -> None:
        self._event_metrics = event_metrics
        self._weekly_metrics = weekly_metrics

    async def execute(self, *, event_id: UUID, now: datetime) -> None:
        await self._event_metrics.lock_event(event_id)
        deleted = await self._event_metrics.delete(event_id)
        if deleted is None:
            return
        await recompute_weeks(self._event_metrics, self._weekly_metrics, {deleted.week_start}, now)
