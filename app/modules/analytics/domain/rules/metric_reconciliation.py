"""The daily reconciliation of the event and weekly metrics with attendances (analytics.md §7
`analytics.recalculate_metrics`; BRQ-13 S8 step 4; BRQ-06 S4 step 2, R7, R8, A8). Pure functions:
the window of the run and the reconciled row."""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Final

from app.modules.analytics.domain.entities import EventMetric
from app.modules.analytics.domain.enums import MetricRecordingStatus
from app.modules.analytics.domain.rules.metric_rates import (
    attendance_rate_percent,
    has_author_record,
)
from app.modules.analytics.domain.rules.metric_week import METRICS_TIMEZONE, metric_week_start

RECONCILIATION_DAYS: Final = 400


@dataclass(frozen=True)
class ReconciliationWindow:
    """Events starting in `[start_from, start_to)`; `weeks` are the Mondays from the week of
    `start_from` to the week of `start_to`, oldest first."""

    start_from: datetime
    start_to: datetime
    weeks: tuple[date, ...]


@dataclass(frozen=True)
class AttendanceCounts:
    """What attendances reports for one event: counts and a status, no user id."""

    start_at: datetime
    recording_status: MetricRecordingStatus
    participant_records: int
    confirmations: int | None


def reconciliation_window(now: datetime) -> ReconciliationWindow:
    """The last `RECONCILIATION_DAYS` Asia/Almaty days up to `now`, widened back to the Monday so
    that every reconciled week is whole."""
    first_week = metric_week_start(now - timedelta(days=RECONCILIATION_DAYS))
    last_week = metric_week_start(now)
    weeks = tuple(
        first_week + timedelta(weeks=index)
        for index in range((last_week - first_week).days // 7 + 1)
    )
    start_from = datetime.combine(first_week, time.min, tzinfo=METRICS_TIMEZONE)
    return ReconciliationWindow(start_from=start_from, start_to=now, weeks=weeks)


def reconciled_metric(
    existing: EventMetric, counts: AttendanceCounts, now: datetime
) -> EventMetric | None:
    """The row with attendances' start, status and counts, its author record and Attendance Rate
    derived by the analytics rules; `None` when nothing changes. Type, category, capacity,
    participants at start and Fill Rate stay as they are."""
    rate = attendance_rate_percent(
        counts.recording_status, counts.participant_records, counts.confirmations
    )
    reconciled = replace(
        existing,
        start_at=counts.start_at,
        week_start=metric_week_start(counts.start_at),
        recording_status=counts.recording_status,
        participant_records=counts.participant_records,
        author_record=has_author_record(counts.recording_status),
        confirmations=counts.confirmations,
        attendance_rate_percent=rate,
    )
    if reconciled == existing:
        return None
    return replace(reconciled, updated_at=now)
