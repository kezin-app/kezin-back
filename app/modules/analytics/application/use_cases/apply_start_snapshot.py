import logging
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.modules.analytics.application.operations.recompute_weeks_operation import (
    recompute_weeks,
)
from app.modules.analytics.domain.entities import EventMetric
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.domain.exceptions import EventFactsMissingError
from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    WeeklyMetricRepository,
)
from app.modules.analytics.domain.rules.metric_rates import fill_rate_percent
from app.modules.analytics.domain.rules.metric_week import metric_week_start

logger = logging.getLogger(__name__)


class ApplyStartSnapshotUseCase:
    """`participations.event.start_snapshotted` → participants at start and Fill Rate (BRQ-06 R9;
    BRQ-13 AC18; Decision Q-ANALYTICS-3). A new row takes type, category and start from
    `EventReader`, the capacity from the payload, and stays `pending` until the evaluation."""

    def __init__(
        self,
        event_metrics: EventMetricRepository,
        weekly_metrics: WeeklyMetricRepository,
        events: EventReader,
    ) -> None:
        self._event_metrics = event_metrics
        self._weekly_metrics = weekly_metrics
        self._events = events

    async def execute(
        self, *, event_id: UUID, going_count: int, capacity: int, now: datetime
    ) -> None:
        await self._event_metrics.lock_event(event_id)
        existing = await self._event_metrics.get(event_id)
        fill_rate = fill_rate_percent(going_count, capacity)
        if existing is not None:
            metric = replace(
                existing,
                participants_at_start=going_count,
                capacity=capacity,
                fill_rate_percent=fill_rate,
                updated_at=now,
            )
        else:
            facts = await self._events.get_event(event_id)
            if facts is None:
                raise EventFactsMissingError(event_id)
            if facts.state == "cancelled":
                logger.info("analytics_metrics_skipped_cancelled event_id=%s", event_id)
                return
            metric = EventMetric(
                event_id=event_id,
                type=EventType(facts.type),
                category_id=facts.category_id,
                start_at=facts.start_at,
                week_start=metric_week_start(facts.start_at),
                recording_status=MetricRecordingStatus.PENDING,
                participant_records=0,
                author_record=False,
                confirmations=None,
                attendance_rate_percent=None,
                participants_at_start=going_count,
                capacity=capacity,
                fill_rate_percent=fill_rate,
                updated_at=now,
            )
        await self._event_metrics.save(metric)
        await recompute_weeks(self._event_metrics, self._weekly_metrics, {metric.week_start}, now)
