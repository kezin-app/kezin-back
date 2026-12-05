from uuid import uuid4

import pytest

from app.modules.analytics.domain.entities import WeekEventCounts
from app.modules.analytics.domain.enums import MetricRecordingStatus
from app.modules.analytics.domain.rules.metric_rates import (
    attendance_rate_percent,
    fill_rate_percent,
    has_author_record,
    participant_record_count,
    rounded_percent,
    weekly_attended_participations,
)

RECORDED = MetricRecordingStatus.RECORDED
NOT_RECORDED = MetricRecordingStatus.NOT_RECORDED
PENDING = MetricRecordingStatus.PENDING


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [
        (8, 10, 80),
        (1, 3, 33),
        (2, 3, 67),
        (1, 8, 13),  # 12.5 rounds half up
        (1, 200, 1),  # 0.5 rounds half up
        (0, 5, 0),
        (5, 5, 100),
        (12, 10, 120),
        (3, 0, None),
        (0, 0, None),
    ],
)
def test_rounded_percent_rounds_half_up_and_is_none_without_a_denominator(
    numerator: int, denominator: int, expected: int | None
) -> None:
    assert rounded_percent(numerator, denominator) == expected


@pytest.mark.parametrize(
    ("status", "records", "confirmations", "expected"),
    [
        (RECORDED, 8, 10, 80),
        (RECORDED, 3, 4, 75),
        (RECORDED, 2, 0, None),  # 0 confirmations is "n/a", never 0 %
        (RECORDED, 0, None, None),
        (NOT_RECORDED, 0, 4, None),
        (PENDING, 0, 4, None),
    ],
)
def test_attendance_rate_is_null_for_no_confirmations_or_an_unrecorded_event(
    status: MetricRecordingStatus, records: int, confirmations: int | None, expected: int | None
) -> None:
    assert attendance_rate_percent(status, records, confirmations) == expected


@pytest.mark.parametrize(
    ("going", "capacity", "expected"),
    [(8, 10, 80), (0, 10, 0), (9, 10, 90), (1, 3, 33), (None, 10, None)],
)
def test_fill_rate_is_going_at_start_over_capacity(
    going: int | None, capacity: int, expected: int | None
) -> None:
    assert fill_rate_percent(going, capacity) == expected


def test_participant_records_exclude_the_organizer_and_repeats() -> None:
    organizer, first, second = uuid4(), uuid4(), uuid4()

    assert participant_record_count([organizer, first, second, first], organizer) == 2
    assert participant_record_count([], organizer) == 0


@pytest.mark.parametrize(
    ("status", "expected"), [(RECORDED, True), (NOT_RECORDED, False), (PENDING, False)]
)
def test_author_record_follows_the_recording_status(
    status: MetricRecordingStatus, expected: bool
) -> None:
    assert has_author_record(status) is expected


def test_weekly_attended_participations_sums_recorded_events_with_the_organizer_record() -> None:
    events = [
        WeekEventCounts(RECORDED, 4, True),
        WeekEventCounts(RECORDED, 2, True),
        WeekEventCounts(NOT_RECORDED, 0, False),
        WeekEventCounts(PENDING, 5, False),
    ]

    assert weekly_attended_participations(events) == 8
    assert weekly_attended_participations([]) == 0
