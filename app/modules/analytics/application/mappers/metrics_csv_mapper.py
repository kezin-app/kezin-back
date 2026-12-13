"""The CSV text of `admin_analytics_export_metrics` (analytics.admin.yaml; BRQ-13 S8 step 5, R14,
AC19): UTF-8 text with a header row and the contract columns, aggregates only. The event id is
the only identifier; a missing Attendance Rate is the literal `n/a`, any other missing number an
empty cell. An event that is not recorded (pending or not recorded) has no participant records
and no Fill Rate, as on the screen (BRQ-13 A23)."""

import csv
import io
from collections.abc import Iterable, Sequence
from typing import Final

from app.modules.analytics.application.dto import EventMetricItem
from app.modules.analytics.domain.entities import WeeklyMetric
from app.modules.analytics.domain.enums import MetricRecordingStatus
from app.modules.analytics.domain.rules.almaty_day import almaty_day

WEEKLY_COLUMNS: Final = ("week_start", "weekly_attended_participations")
EVENT_COLUMNS: Final = (
    "event_id",
    "type",
    "category",
    "start_date",
    "recording_status",
    "participant_records",
    "confirmations",
    "attendance_rate",
    "participants_at_start",
    "capacity",
    "fill_rate",
)
MISSING_ATTENDANCE_RATE: Final = "n/a"


def weekly_metrics_csv(weeks: Iterable[WeeklyMetric]) -> str:
    """One line per week: its Monday and its Weekly Attended Participations."""
    return _csv_text(
        WEEKLY_COLUMNS,
        ([week.week_start.isoformat(), str(week.weekly_attended_participations)] for week in weeks),
    )


def event_metrics_csv(items: Iterable[EventMetricItem]) -> str:
    """One line per event: its id, type, category name in the request language, Almaty start
    day, recording status and the numbers of both rates."""
    return _csv_text(EVENT_COLUMNS, (_event_row(item) for item in items))


def _event_row(item: EventMetricItem) -> list[str]:
    metric = item.metric
    is_recorded = metric.recording_status is MetricRecordingStatus.RECORDED
    return [
        str(metric.event_id),
        metric.type.value,
        item.category.name,
        almaty_day(metric.start_at).isoformat(),
        metric.recording_status.value,
        _number(metric.participant_records if is_recorded else None),
        _number(metric.confirmations),
        _number(metric.attendance_rate_percent, missing=MISSING_ATTENDANCE_RATE),
        _number(metric.participants_at_start),
        str(metric.capacity),
        _number(metric.fill_rate_percent if is_recorded else None),
    ]


def _number(value: int | None, *, missing: str = "") -> str:
    return missing if value is None else str(value)


def _csv_text(columns: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return buffer.getvalue()
