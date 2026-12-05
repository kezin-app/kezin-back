import logging
from collections.abc import Sequence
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
from app.modules.analytics.domain.rules.metric_rates import (
    attendance_rate_percent,
    fill_rate_percent,
    has_author_record,
    participant_record_count,
)
from app.modules.analytics.domain.rules.metric_week import metric_week_start

logger = logging.getLogger(__name__)


class UpsertEventMetricsUseCase:
    """`attendances.event.evaluated` / `attendances.recording.corrected` → the event's counts and
    Attendance Rate, then its week (BRQ-13 S8 step 4; BRQ-06 R7, R8, A8). A late evaluation
    never overwrites a row that is no longer pending. Participant user ids are counted and
    dropped. Type, category and capacity of a new row come from `EventReader`."""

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
        self,
        *,
        event_id: UUID,
        organizer_id: UUID,
        start_at: datetime,
        recording_status: MetricRecordingStatus,
        participant_user_ids: Sequence[UUID],
        confirmations_count: int,
        is_correction: bool,
        now: datetime,
    ) -> None:
        await self._event_metrics.lock_event(event_id)
        existing = await self._event_metrics.get(event_id)
        if (
            not is_correction
            and existing is not None
            and existing.recording_status is not MetricRecordingStatus.PENDING
        ):
            # The evaluation is emitted once per event: a row already evaluated means a
            # correction (or the reconciliation) is newer, so a late evaluation is stale.
            logger.info("analytics_metrics_skipped_stale_evaluation event_id=%s", event_id)
            return
        if existing is None:
            facts = await self._events.get_event(event_id)
            if facts is None:
                raise EventFactsMissingError(event_id)
            if facts.state == "cancelled":
                logger.info("analytics_metrics_skipped_cancelled event_id=%s", event_id)
                return
            event_type, category_id, capacity = (
                EventType(facts.type),
                facts.category_id,
                facts.capacity,
            )
            participants_at_start: int | None = None
        else:
            event_type, category_id, capacity = (
                existing.type,
                existing.category_id,
                existing.capacity,
            )
            participants_at_start = existing.participants_at_start
        records = participant_record_count(participant_user_ids, organizer_id)
        week_start = metric_week_start(start_at)
        await self._event_metrics.save(
            EventMetric(
                event_id=event_id,
                type=event_type,
                category_id=category_id,
                start_at=start_at,
                week_start=week_start,
                recording_status=recording_status,
                participant_records=records,
                author_record=has_author_record(recording_status),
                confirmations=confirmations_count,
                attendance_rate_percent=attendance_rate_percent(
                    recording_status, records, confirmations_count
                ),
                participants_at_start=participants_at_start,
                capacity=capacity,
                fill_rate_percent=fill_rate_percent(participants_at_start, capacity),
                updated_at=now,
            )
        )
        weeks = {week_start} if existing is None else {week_start, existing.week_start}
        await recompute_weeks(self._event_metrics, self._weekly_metrics, weeks, now)
