import logging
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_metrics import AttendanceMetricsReader
from app.common.contracts.event_facts import EventReader
from app.modules.analytics.application.operations.recompute_weeks_operation import (
    recompute_weeks,
)
from app.modules.analytics.domain.entities import EventMetric
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    MetricsStateRepository,
    UnitOfWork,
    WeeklyMetricRepository,
)
from app.modules.analytics.domain.rules.metric_rates import (
    attendance_rate_percent,
    has_author_record,
)
from app.modules.analytics.domain.rules.metric_reconciliation import (
    AttendanceCounts,
    reconciled_metric,
    reconciliation_window,
)
from app.modules.analytics.domain.rules.metric_week import metric_week_start

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _ListedEvent:
    event_id: UUID
    counts: AttendanceCounts


@dataclass
class RecalculationOutcome:
    """Counts of one run, for the summary log and the tests; no identifiers."""

    updated: int = 0
    created: int = 0
    skipped_without_facts: int = 0
    skipped_newer: int = 0
    weeks_failed: int = 0
    weeks_not_compared: int = 0
    mismatches: int = 0
    recalculated: bool = False


class RecalculateMetricsUseCase:
    """`analytics.recalculate_metrics` (analytics-design.md "Reconciliation"; analytics.md §7;
    BRQ-13 S8 step 4; BRQ-06 S4 step 2, R7, R8, A8).

    1. On the listing session, every reader call of the run: the event metrics of the window and
       the weekly number of each of its weeks. A reader exception propagates before any write, so
       the run aborts with nothing written and the worker retries it. The listing transaction
       ends there.
    2. Each week of the window in a session of its own: the events attendances lists for that
       week are locked in ascending id order, the matching rows take attendances' start, status
       and counts (a row written after the run read attendances is left to that newer delivery),
       a missing row is created only from `EventReader` facts, and the affected weeks are
       recomputed. Nothing is deleted. A failing week is rolled back, logged at ERROR and left
       for the next run.
    3. In a final session, each week is compared with attendances' number
       (`analytics_weekly_mismatch` at ERROR) and, when no week failed, `last_recalculated_at`
       is set to the run time. A failed week, and a week with an event attendances still has
       `pending` (attendances counts its participant records, analytics only recorded events),
       is not compared.
    """

    def __init__(
        self,
        listing_reader: AttendanceMetricsReader,
        listing_unit_of_work: UnitOfWork,
        new_session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        event_metrics_for: Callable[[AsyncSession], EventMetricRepository],
        weekly_metrics_for: Callable[[AsyncSession], WeeklyMetricRepository],
        state_for: Callable[[AsyncSession], MetricsStateRepository],
        events_for: Callable[[AsyncSession], EventReader],
        unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    ) -> None:
        self._listing_reader = listing_reader
        self._listing_unit_of_work = listing_unit_of_work
        self._new_session = new_session
        self._event_metrics_for = event_metrics_for
        self._weekly_metrics_for = weekly_metrics_for
        self._state_for = state_for
        self._events_for = events_for
        self._unit_of_work_for = unit_of_work_for

    async def execute(self, now: datetime) -> RecalculationOutcome:
        window = reconciliation_window(now)
        listed = await self._listing_reader.list_event_metrics(window.start_from, window.start_to)
        attendances_weeks = {
            week: await self._listing_reader.weekly_attended_participations(week)
            for week in window.weeks
        }
        # Every reader call is done: the listing transaction ends before the first write.
        await self._listing_unit_of_work.rollback()

        by_week: dict[date, list[_ListedEvent]] = defaultdict(list)
        not_compared: set[date] = set()
        for item in listed:
            counts = AttendanceCounts(
                start_at=item.start_at,
                recording_status=MetricRecordingStatus(item.recording_status.value),
                participant_records=item.participant_records,
                confirmations=item.confirmations,
            )
            week = metric_week_start(item.start_at)
            by_week[week].append(_ListedEvent(item.event_id, counts))
            if counts.recording_status is MetricRecordingStatus.PENDING:
                not_compared.add(week)

        outcome = RecalculationOutcome()
        for week in window.weeks:
            if not await self._reconcile_week(week, by_week.get(week, []), now, outcome):
                not_compared.add(week)
        compared = {
            week: value for week, value in attendances_weeks.items() if week not in not_compared
        }
        outcome.weeks_not_compared = len(attendances_weeks) - len(compared)
        await self._finish(compared, now, outcome)
        logger.log(
            logging.WARNING if outcome.weeks_failed or outcome.mismatches else logging.INFO,
            "analytics_metrics_reconciled weeks=%s updated=%s created=%s "
            "skipped_without_facts=%s skipped_newer=%s weeks_failed=%s weeks_not_compared=%s "
            "mismatches=%s",
            len(window.weeks),
            outcome.updated,
            outcome.created,
            outcome.skipped_without_facts,
            outcome.skipped_newer,
            outcome.weeks_failed,
            outcome.weeks_not_compared,
            outcome.mismatches,
        )
        return outcome

    async def _reconcile_week(
        self,
        week: date,
        listed: Sequence[_ListedEvent],
        now: datetime,
        outcome: RecalculationOutcome,
    ) -> bool:
        """Reconciles one week in a session of its own; `False` when it failed and was rolled
        back."""
        week_outcome = RecalculationOutcome()
        try:
            async with self._new_session() as session:
                unit_of_work = self._unit_of_work_for(session)
                try:
                    event_metrics = self._event_metrics_for(session)
                    events = self._events_for(session)
                    affected = {week}
                    for item in sorted(listed, key=lambda listed_event: listed_event.event_id):
                        await event_metrics.lock_event(item.event_id)
                        existing = await event_metrics.get(item.event_id)
                        if existing is None:
                            created = await self._created_metric(events, item, now)
                            if created is None:
                                week_outcome.skipped_without_facts += 1
                                continue
                            await event_metrics.save(created)
                            week_outcome.created += 1
                            continue
                        if existing.updated_at > now:
                            # A delivery committed after the run read attendances is newer.
                            week_outcome.skipped_newer += 1
                            continue
                        reconciled = reconciled_metric(existing, item.counts, now)
                        if reconciled is None:
                            continue
                        await event_metrics.save(reconciled)
                        affected.add(existing.week_start)
                        week_outcome.updated += 1
                    await recompute_weeks(
                        event_metrics, self._weekly_metrics_for(session), affected, now
                    )
                    await unit_of_work.commit()
                except BaseException:
                    await unit_of_work.rollback()
                    raise
        except Exception as error:
            logger.error(
                "analytics_metrics_week_failed week=%s error=%s",
                week,
                type(error).__name__,
                exc_info=True,
            )
            outcome.weeks_failed += 1
            return False
        outcome.updated += week_outcome.updated
        outcome.created += week_outcome.created
        outcome.skipped_without_facts += week_outcome.skipped_without_facts
        outcome.skipped_newer += week_outcome.skipped_newer
        return True

    async def _created_metric(
        self, events: EventReader, item: _ListedEvent, now: datetime
    ) -> EventMetric | None:
        """A row attendances knows and analytics lacks, from `EventReader` facts only. A pending
        event waits for its evaluation; an unknown or cancelled event is never created."""
        counts = item.counts
        if counts.recording_status is MetricRecordingStatus.PENDING:
            return None
        facts = await events.get_event(item.event_id)
        if facts is None or facts.state == "cancelled":
            return None
        return EventMetric(
            event_id=item.event_id,
            type=EventType(facts.type),
            category_id=facts.category_id,
            start_at=counts.start_at,
            week_start=metric_week_start(counts.start_at),
            recording_status=counts.recording_status,
            participant_records=counts.participant_records,
            author_record=has_author_record(counts.recording_status),
            confirmations=counts.confirmations,
            attendance_rate_percent=attendance_rate_percent(
                counts.recording_status, counts.participant_records, counts.confirmations
            ),
            participants_at_start=None,
            capacity=facts.capacity,
            fill_rate_percent=None,
            updated_at=now,
        )

    async def _finish(
        self, attendances_weeks: Mapping[date, int], now: datetime, outcome: RecalculationOutcome
    ) -> None:
        async with self._new_session() as session:
            unit_of_work = self._unit_of_work_for(session)
            try:
                weekly_metrics = self._weekly_metrics_for(session)
                for week, attendances_value in attendances_weeks.items():
                    analytics_value = await weekly_metrics.get(week) or 0
                    if analytics_value != attendances_value:
                        outcome.mismatches += 1
                        logger.error(
                            "analytics_weekly_mismatch week=%s analytics=%s attendances=%s",
                            week,
                            analytics_value,
                            attendances_value,
                        )
                if outcome.weeks_failed == 0:
                    await self._state_for(session).set_last_recalculated_at(now)
                    outcome.recalculated = True
                await unit_of_work.commit()
            except BaseException:
                await unit_of_work.rollback()
                raise
