"""The CSV text of the metrics export (story 22-8): header row and contract columns, the Almaty
start day, `n/a` for a missing Attendance Rate, empty cells for other missing numbers, quoting."""

import csv
import io
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.modules.analytics.application.dto import EventMetricItem
from app.modules.analytics.application.mappers.metrics_csv_mapper import (
    event_metrics_csv,
    weekly_metrics_csv,
)
from app.modules.analytics.domain.entities import WeeklyMetric
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from tests.analytics.fakes import NOW, make_event_metric

EVENT_ID = UUID("00000000-0000-4000-8000-000000000001")
CATEGORY = CatalogItemValue(
    id=UUID("00000000-0000-4000-8000-0000000000c1"),
    name='Board games, "classic"',
    slug="board-games",
    is_active=True,
)


def _rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


def test_the_weekly_csv_has_the_header_and_one_line_per_week() -> None:
    text = weekly_metrics_csv(
        [
            WeeklyMetric(
                week_start=date(2026, 11, 30), weekly_attended_participations=12, updated_at=NOW
            ),
            WeeklyMetric(
                week_start=date(2026, 11, 2), weekly_attended_participations=0, updated_at=NOW
            ),
        ]
    )

    assert text == ("week_start,weekly_attended_participations\n2026-11-30,12\n2026-11-02,0\n")


def test_an_empty_block_is_the_header_only() -> None:
    assert weekly_metrics_csv([]) == "week_start,weekly_attended_participations\n"
    assert _rows(event_metrics_csv([])) == [
        [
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
        ]
    ]


def test_an_event_line_holds_the_aggregates_with_the_almaty_start_day() -> None:
    metric = replace(
        make_event_metric(
            event_id=EVENT_ID,
            start_at=datetime(2026, 11, 30, 19, 30, tzinfo=UTC),
            participant_records=7,
            confirmations=10,
            attendance_rate_percent=70,
            participants_at_start=8,
            capacity=10,
            fill_rate_percent=80,
        ),
        type=EventType.PRIVATE,
        category_id=CATEGORY.id,
    )

    rows = _rows(event_metrics_csv([EventMetricItem(metric=metric, category=CATEGORY)]))

    assert rows[1] == [
        str(EVENT_ID),
        "private",
        'Board games, "classic"',
        "2026-12-01",
        "recorded",
        "7",
        "10",
        "70",
        "8",
        "10",
        "80",
    ]


def test_a_missing_attendance_rate_is_na_and_other_missing_numbers_are_empty() -> None:
    zero_confirmations = make_event_metric(
        event_id=EVENT_ID, confirmations=0, attendance_rate_percent=None
    )
    pending = make_event_metric(
        recording_status=MetricRecordingStatus.PENDING,
        participant_records=0,
        confirmations=None,
        attendance_rate_percent=None,
        participants_at_start=None,
        fill_rate_percent=None,
    )

    rows = _rows(
        event_metrics_csv(
            [
                EventMetricItem(metric=zero_confirmations, category=CATEGORY),
                EventMetricItem(metric=pending, category=CATEGORY),
            ]
        )
    )

    assert rows[1][6:] == ["0", "n/a", "8", "10", "80"]
    assert rows[2][4:] == ["pending", "", "", "n/a", "", "10", ""]


def test_a_category_name_with_a_comma_or_quote_is_quoted() -> None:
    text = event_metrics_csv([EventMetricItem(metric=make_event_metric(), category=CATEGORY)])

    assert '"Board games, ""classic"""' in text


@pytest.mark.parametrize(
    "status", [MetricRecordingStatus.NOT_RECORDED, MetricRecordingStatus.PENDING]
)
def test_an_event_that_is_not_recorded_has_no_records_and_no_fill_rate(
    status: MetricRecordingStatus,
) -> None:
    metric = make_event_metric(
        recording_status=status,
        participant_records=3,
        confirmations=9,
        attendance_rate_percent=None,
        participants_at_start=9,
        capacity=20,
        fill_rate_percent=45,
    )

    rows = _rows(event_metrics_csv([EventMetricItem(metric=metric, category=CATEGORY)]))

    assert rows[1][5:] == ["", "9", "n/a", "9", "20", ""]
