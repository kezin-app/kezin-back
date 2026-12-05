"""`admin_analytics_export_metrics` through the real app and the migrated tables (story 22-8):
the CSV of both blocks with the contract columns, the screen's filters and Almaty days, `n/a`
for a missing Attendance Rate, the `csv_export` access entry written with the export and rolled
back with a failed one, the range rule and the roles (super_admin and admin only)."""

import csv
import io
from collections.abc import Generator, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.common.contracts.catalogs import CatalogItemValue
from app.core.dependencies import get_catalog_reader
from app.modules.analytics.domain.entities import EventMetric
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditAccessEntryModel
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_models import CategoryModel
from tests.analytics.fakes import NOW, make_event_metric
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

EXPORT = "/v1/admin/analytics/metrics/export"
PERIOD = {"from": "2026-11-01", "to": "2026-12-31"}
EVENT_HEADER = [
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


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture()
def category_id() -> Generator[UUID]:
    """One catalog category; the catalog tables are exempt from the per-test reset."""
    identifier = uuid4()

    async def add(session: Any) -> None:
        session.add(
            CategoryModel(
                id=identifier,
                slug=f"analytics-export-{identifier.hex[:12]}",
                name_ru="Настольные игры",
                name_kk="Үстел ойындары",
                name_en="Board games",
            )
        )
        await session.commit()

    async def remove(session: Any) -> None:
        await session.execute(delete(CategoryModel).where(CategoryModel.id == identifier))
        await session.commit()

    run_db_operation(add)
    yield identifier
    run_db_operation(remove)


def _headers(client: TestClient, role: str = "admin", language: str | None = None) -> Any:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200, response.text
    headers = auth_headers(response.json()["access_token"])
    if language is not None:
        headers["Accept-Language"] = language
    return headers


def _seed(*metrics: EventMetric, weeks: dict[date, int] | None = None) -> None:
    async def operation(session: Any) -> None:
        event_metrics = SqlAlchemyEventMetricRepository(session)
        for metric in metrics:
            await event_metrics.save(metric)
        weekly = SqlAlchemyWeeklyMetricRepository(session)
        for week_start, value in (weeks or {}).items():
            await weekly.save(week_start, value, NOW)
        await session.commit()

    run_db_operation(operation)


def _access_entries() -> list[AuditAccessEntryModel]:
    async def read(session: Any) -> list[AuditAccessEntryModel]:
        statement = select(AuditAccessEntryModel).where(
            AuditAccessEntryModel.object_type == "analytics_metrics"
        )
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _rows(response: Any) -> list[list[str]]:
    assert response.status_code == 200, response.text
    return list(csv.reader(io.StringIO(response.content.decode("utf-8"))))


def test_the_weekly_export_holds_the_weeks_of_the_period_newest_first_and_is_logged(
    client: TestClient,
) -> None:
    _seed(weeks={date(2026, 10, 26): 9, date(2026, 11, 2): 4, date(2026, 11, 30): 12})

    response = client.get(EXPORT, headers=_headers(client), params={**PERIOD, "block": "weekly"})

    assert _rows(response) == [
        ["week_start", "weekly_attended_participations"],
        ["2026-11-30", "12"],
        ["2026-11-02", "4"],
    ]
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == (
        'attachment; filename="kezin-metrics-weekly-2026-11-01_2026-12-31.csv"'
    )
    entries = _access_entries()
    assert [
        (entry.access_kind, entry.actor_role, entry.object_id, entry.reason, entry.details)
        for entry in entries
    ] == [
        (
            "csv_export",
            "admin",
            None,
            "weekly",
            {"block": "weekly", "from": "2026-11-01", "to": "2026-12-31"},
        )
    ]


def test_the_event_export_holds_every_row_of_the_screen_with_n_a_and_the_localized_category(
    client: TestClient, category_id: UUID
) -> None:
    measured = replace(
        make_event_metric(
            start_at=datetime(2026, 11, 30, 19, 30, tzinfo=UTC),
            participant_records=7,
            confirmations=10,
            attendance_rate_percent=70,
            participants_at_start=8,
            capacity=10,
            fill_rate_percent=80,
        ),
        category_id=category_id,
    )
    without_confirmations = replace(
        make_event_metric(
            start_at=datetime(2026, 11, 10, 9, 0, tzinfo=UTC),
            participant_records=0,
            confirmations=0,
            attendance_rate_percent=None,
        ),
        category_id=category_id,
    )
    not_recorded = replace(
        make_event_metric(
            start_at=datetime(2026, 11, 5, 9, 0, tzinfo=UTC),
            recording_status=MetricRecordingStatus.NOT_RECORDED,
            participant_records=0,
            confirmations=None,
            attendance_rate_percent=None,
            participants_at_start=None,
            fill_rate_percent=None,
        ),
        category_id=category_id,
    )
    before_the_period = replace(
        make_event_metric(start_at=datetime(2026, 10, 31, 18, 59, tzinfo=UTC)),
        category_id=category_id,
    )
    many = [
        replace(
            make_event_metric(start_at=datetime(2026, 11, 20, 9, 0, tzinfo=UTC)),
            category_id=category_id,
        )
        for _ in range(105)
    ]
    _seed(measured, without_confirmations, not_recorded, before_the_period, *many)

    response = client.get(
        EXPORT,
        headers=_headers(client, "super_admin", language="en"),
        params={**PERIOD, "block": "events"},
    )

    rows = _rows(response)
    assert rows[0] == EVENT_HEADER
    assert len(rows) == 1 + 3 + 105
    by_id = {row[0]: row for row in rows[1:]}
    assert str(before_the_period.event_id) not in by_id
    assert by_id[str(measured.event_id)] == [
        str(measured.event_id),
        "public",
        "Board games",
        "2026-12-01",
        "recorded",
        "7",
        "10",
        "70",
        "8",
        "10",
        "80",
    ]
    assert by_id[str(without_confirmations.event_id)][6:8] == ["0", "n/a"]
    assert by_id[str(not_recorded.event_id)][4:] == [
        "not_recorded",
        "0",
        "",
        "n/a",
        "",
        "10",
        "",
    ]
    assert rows[1][0] == str(measured.event_id)
    assert rows[-1][0] == str(not_recorded.event_id)
    assert [entry.reason for entry in _access_entries()] == ["events"]


def test_the_event_export_applies_the_type_and_category_filters_in_the_request_language(
    client: TestClient, category_id: UUID
) -> None:
    kept = replace(make_event_metric(), category_id=category_id, type=EventType.PRIVATE)
    other_type = replace(make_event_metric(), category_id=category_id)
    other_category = replace(make_event_metric(), type=EventType.PRIVATE)
    _seed(kept, other_type, other_category)

    response = client.get(
        EXPORT,
        headers=_headers(client, language="ru"),
        params={
            **PERIOD,
            "block": "events",
            "event_type": "private",
            "category_id": str(category_id),
        },
    )

    rows = _rows(response)
    assert [row[:3] for row in rows[1:]] == [[str(kept.event_id), "private", "Настольные игры"]]
    assert _access_entries()[0].details == {
        "block": "events",
        "from": "2026-11-01",
        "to": "2026-12-31",
        "event_type": "private",
        "category_id": str(category_id),
    }


def test_an_empty_period_exports_the_header_only(client: TestClient) -> None:
    response = client.get(EXPORT, headers=_headers(client), params={**PERIOD, "block": "events"})

    assert _rows(response) == [EVENT_HEADER]
    assert len(_access_entries()) == 1


class _FailingCatalogs:
    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        raise ConnectionError("catalog unavailable")


def test_a_failed_export_rolls_its_access_entry_back(client: TestClient) -> None:
    _seed(make_event_metric())
    application: Any = client.app
    application.dependency_overrides[get_catalog_reader] = _FailingCatalogs
    try:
        response = client.get(
            EXPORT, headers=_headers(client), params={**PERIOD, "block": "events"}
        )
    finally:
        application.dependency_overrides.pop(get_catalog_reader, None)

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    assert _access_entries() == []


@pytest.mark.parametrize(
    ("first", "last"),
    [("2026-12-02", "2026-12-01"), ("2026-01-01", "2027-02-06")],
)
def test_an_invalid_period_is_refused_and_not_logged(
    client: TestClient, first: str, last: str
) -> None:
    response = client.get(
        EXPORT, headers=_headers(client), params={"from": first, "to": last, "block": "weekly"}
    )

    assert_error_response(response, status=422, error_code="ANALYTICS_RANGE_INVALID")
    assert _access_entries() == []


@pytest.mark.parametrize(
    "params",
    [
        PERIOD,
        {**PERIOD, "block": "funnel"},
        {**PERIOD, "block": "events", "event_type": "secret"},
        {**PERIOD, "block": "events", "category_id": "not-a-uuid"},
        {"from": "2026-11-01", "block": "weekly"},
    ],
)
def test_missing_or_malformed_query_values_are_refused(
    client: TestClient, params: dict[str, str]
) -> None:
    response = client.get(EXPORT, headers=_headers(client), params=params)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _access_entries() == []


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_a_moderator_and_support_are_refused(client: TestClient, role: str) -> None:
    response = client.get(
        EXPORT, headers=_headers(client, role), params={**PERIOD, "block": "weekly"}
    )

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _access_entries() == []


def test_an_unauthenticated_export_is_refused(client: TestClient) -> None:
    response = client.get(EXPORT, params={**PERIOD, "block": "weekly"})

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
