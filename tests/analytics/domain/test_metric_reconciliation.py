import itertools
from datetime import UTC, date, datetime, timedelta

import pytest

from app.modules.analytics.domain.enums import MetricRecordingStatus
from app.modules.analytics.domain.rules.metric_reconciliation import (
    RECONCILIATION_DAYS,
    AttendanceCounts,
    reconciled_metric,
    reconciliation_window,
)
from app.modules.analytics.domain.rules.metric_week import METRICS_TIMEZONE
from tests.analytics.fakes import NOW, START_AT, WEEK, make_event_metric


def _counts(**overrides: object) -> AttendanceCounts:
    values: dict[str, object] = {
        "start_at": START_AT,
        "recording_status": MetricRecordingStatus.RECORDED,
        "participant_records": 3,
        "confirmations": 4,
    }
    values.update(overrides)
    return AttendanceCounts(**values)  # type: ignore[arg-type]


def test_window_reaches_back_400_days_to_a_whole_week() -> None:
    # Saturday 2026-12-05 22:30 UTC = Sunday 03:30 Almaty; 400 days earlier is Saturday
    # 2025-11-01 03:30 in Almaty, whose week starts Monday 2025-10-27.
    now = datetime(2026, 12, 5, 22, 30, tzinfo=UTC)

    window = reconciliation_window(now)

    assert window.start_from == datetime(2025, 10, 27, tzinfo=METRICS_TIMEZONE)
    assert window.start_to == now
    assert window.weeks[0] == date(2025, 10, 27)
    assert window.weeks[-1] == date(2026, 11, 30)
    assert all(week.weekday() == 0 for week in window.weeks)
    assert all(b - a == timedelta(weeks=1) for a, b in itertools.pairwise(window.weeks))
    assert window.start_from <= now - timedelta(days=RECONCILIATION_DAYS)


def test_window_uses_the_almaty_day_of_the_run() -> None:
    # Sunday 2026-12-06 19:30 UTC is already Monday 00:30 in Almaty: a new week is included.
    window = reconciliation_window(datetime(2026, 12, 6, 19, 30, tzinfo=UTC))

    assert window.weeks[-1] == date(2026, 12, 7)


def test_unchanged_row_is_not_rewritten() -> None:
    assert reconciled_metric(make_event_metric(), _counts(), NOW + timedelta(days=1)) is None


@pytest.mark.parametrize(
    ("records", "confirmations", "rate"), [(2, 3, 67), (1, 3, 33), (2, 0, None), (2, None, None)]
)
def test_counts_and_rate_follow_attendances(
    records: int, confirmations: int | None, rate: int | None
) -> None:
    later = NOW + timedelta(days=1)

    result = reconciled_metric(
        make_event_metric(),
        _counts(participant_records=records, confirmations=confirmations),
        later,
    )

    assert result is not None
    assert result.participant_records == records
    assert result.confirmations == confirmations
    assert result.attendance_rate_percent == rate
    assert result.updated_at == later


def test_not_recorded_drops_the_author_record_and_the_rate() -> None:
    result = reconciled_metric(
        make_event_metric(),
        _counts(recording_status=MetricRecordingStatus.NOT_RECORDED),
        NOW,
    )

    assert result is not None
    assert result.author_record is False
    assert result.attendance_rate_percent is None


def test_moved_start_moves_the_week_and_keeps_the_event_facts() -> None:
    existing = make_event_metric()
    moved_start = START_AT + timedelta(days=7)

    result = reconciled_metric(existing, _counts(start_at=moved_start), NOW)

    assert result is not None
    assert result.week_start == WEEK + timedelta(days=7)
    assert (result.type, result.category_id, result.capacity) == (
        existing.type,
        existing.category_id,
        existing.capacity,
    )
    assert (result.participants_at_start, result.fill_rate_percent) == (8, 80)
