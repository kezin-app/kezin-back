"""`admin_analytics_list_weekly_metrics` and `admin_analytics_list_event_metrics` through the real
app and the migrated tables (story 22-7): the period on Asia/Almaty days, the 400-day rule,
filters, sort keys with null rates last, paging, the localized category, `last_recalculated_at`,
empty lists and the role check (support 403)."""

from collections.abc import Generator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.modules.analytics.domain.entities import EventMetric
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_metrics_state_repository import (
    SqlAlchemyMetricsStateRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_models import CategoryModel
from tests.analytics.fakes import NOW, make_event_metric
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

WEEKLY = "/v1/admin/analytics/metrics/weekly"
EVENTS = "/v1/admin/analytics/metrics/events"
RECALCULATED_AT = datetime(2026, 12, 5, 22, 30, tzinfo=UTC)
PERIOD = {"from": "2026-11-01", "to": "2026-12-31"}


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
                slug=f"analytics-{identifier.hex[:12]}",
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


def _headers(client: TestClient, role: str = "moderator", language: str | None = None) -> Any:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200, response.text
    headers = auth_headers(response.json()["access_token"])
    if language is not None:
        headers["Accept-Language"] = language
    return headers


def _seed(
    *metrics: EventMetric,
    weeks: dict[date, int] | None = None,
    recalculated_at: datetime | None = None,
) -> None:
    async def operation(session: Any) -> None:
        event_metrics = SqlAlchemyEventMetricRepository(session)
        for metric in metrics:
            await event_metrics.save(metric)
        weekly = SqlAlchemyWeeklyMetricRepository(session)
        for week_start, value in (weeks or {}).items():
            await weekly.save(week_start, value, NOW)
        if recalculated_at is not None:
            await SqlAlchemyMetricsStateRepository(session).set_last_recalculated_at(
                recalculated_at
            )
        await session.commit()

    run_db_operation(operation)


def _metric(start_at: datetime, category: UUID, **overrides: Any) -> EventMetric:
    return replace(make_event_metric(start_at=start_at, **overrides), category_id=category)


def test_the_weekly_list_shows_the_weeks_of_the_period_and_the_recalculation_time(
    client: TestClient,
) -> None:
    _seed(
        weeks={
            date(2026, 10, 26): 9,
            date(2026, 11, 2): 4,
            date(2026, 11, 9): 0,
            date(2026, 11, 30): 12,
            date(2027, 1, 4): 7,
        },
        recalculated_at=RECALCULATED_AT,
    )
    headers = _headers(client)

    default = client.get(WEEKLY, headers=headers, params=PERIOD)
    ascending = client.get(
        WEEKLY, headers=headers, params={**PERIOD, "sorting_method": "asc", "limit": 2}
    )
    second_page = client.get(
        WEEKLY,
        headers=headers,
        params={**PERIOD, "sorting_method": "asc", "limit": 2, "page_number": 2},
    )

    assert default.status_code == 200, default.text
    body = default.json()
    assert_matches_contract_schema(body, "AdminAnalyticsWeeklyMetricPageResponse")
    assert [
        (item["week_start"], item["weekly_attended_participations"]) for item in body["items"]
    ] == [
        ("2026-11-30", 12),
        ("2026-11-09", 0),
        ("2026-11-02", 4),
    ]
    assert datetime.fromisoformat(body["last_recalculated_at"]) == RECALCULATED_AT
    assert body["pagination"]["total_items"] == 3
    assert [item["week_start"] for item in ascending.json()["items"]] == [
        "2026-11-02",
        "2026-11-09",
    ]
    assert ascending.json()["pagination"]["has_next"] is True
    assert [item["week_start"] for item in second_page.json()["items"]] == ["2026-11-30"]


def test_no_weeks_and_no_recalculation_give_an_empty_list(client: TestClient) -> None:
    response = client.get(WEEKLY, headers=_headers(client, "super_admin"), params=PERIOD)

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "AdminAnalyticsWeeklyMetricPageResponse")
    assert response.json()["items"] == []
    assert response.json()["last_recalculated_at"] is None
    assert response.json()["pagination"]["total_items"] == 0


@pytest.mark.parametrize("path", [WEEKLY, EVENTS])
@pytest.mark.parametrize(
    ("first", "last"),
    [("2026-12-02", "2026-12-01"), ("2026-01-01", "2027-02-06")],
)
def test_a_period_ending_before_it_starts_or_over_400_days_is_refused(
    client: TestClient, path: str, first: str, last: str
) -> None:
    response = client.get(path, headers=_headers(client), params={"from": first, "to": last})

    assert_error_response(response, status=422, error_code="ANALYTICS_RANGE_INVALID")


@pytest.mark.parametrize("path", [WEEKLY, EVENTS])
def test_a_period_of_exactly_400_days_is_accepted(client: TestClient, path: str) -> None:
    response = client.get(
        path, headers=_headers(client), params={"from": "2026-01-01", "to": "2027-02-05"}
    )

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("path", [WEEKLY, EVENTS])
@pytest.mark.parametrize(
    "params",
    [
        {},
        {"from": "2026-11-01"},
        {"from": "", "to": "2026-12-31"},
        {"from": "2026-13-01", "to": "2026-12-31"},
        {**PERIOD, "limit": 0},
        {**PERIOD, "limit": 101},
        {**PERIOD, "page_number": 0},
        {**PERIOD, "sorting_method": "up"},
        {**PERIOD, "sort_key": ""},
    ],
)
def test_missing_or_malformed_query_values_are_refused(
    client: TestClient, path: str, params: dict[str, Any]
) -> None:
    response = client.get(path, headers=_headers(client), params=params)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


@pytest.mark.parametrize(
    ("path", "sort_key"),
    [(WEEKLY, "start_at"), (EVENTS, "week_start"), (EVENTS, "capacity")],
)
def test_a_sort_key_outside_the_contract_is_refused(
    client: TestClient, path: str, sort_key: str
) -> None:
    response = client.get(path, headers=_headers(client), params={**PERIOD, "sort_key": sort_key})

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


@pytest.mark.parametrize("path", [WEEKLY, EVENTS])
def test_support_is_refused_and_a_moderator_and_an_admin_read(
    client: TestClient, path: str
) -> None:
    refused = client.get(path, headers=_headers(client, "support"), params=PERIOD)

    assert_error_response(refused, status=403, error_code="FORBIDDEN")
    for role in ("moderator", "admin", "super_admin"):
        assert client.get(path, headers=_headers(client, role), params=PERIOD).status_code == 200


def test_the_event_list_takes_events_by_their_almaty_start_day_with_their_numbers(
    client: TestClient, category_id: UUID
) -> None:
    first_almaty_minute = _metric(datetime(2026, 10, 31, 19, 0, tzinfo=UTC), category_id)
    before_the_period = _metric(datetime(2026, 10, 31, 18, 59, tzinfo=UTC), category_id)
    last_almaty_minute = _metric(datetime(2026, 12, 31, 18, 59, tzinfo=UTC), category_id)
    after_the_period = _metric(datetime(2026, 12, 31, 19, 0, tzinfo=UTC), category_id)
    _seed(
        first_almaty_minute,
        before_the_period,
        last_almaty_minute,
        after_the_period,
        recalculated_at=RECALCULATED_AT,
    )

    response = client.get(EVENTS, headers=_headers(client, language="en"), params=PERIOD)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAnalyticsEventMetricPageResponse")
    assert [item["event_id"] for item in body["items"]] == [
        str(last_almaty_minute.event_id),
        str(first_almaty_minute.event_id),
    ]
    assert datetime.fromisoformat(body["last_recalculated_at"]) == RECALCULATED_AT
    item = body["items"][0]
    assert item == {
        "event_id": str(last_almaty_minute.event_id),
        "type": "public",
        "category": {"id": str(category_id), "name": "Board games"},
        "start_at": item["start_at"],
        "recording_status": "recorded",
        "participant_records": 3,
        "confirmations": 4,
        "attendance_rate_percent": 75,
        "participants_at_start": 8,
        "capacity": 10,
        "fill_rate_percent": 80,
        "updated_at": item["updated_at"],
    }
    assert datetime.fromisoformat(item["start_at"]) == last_almaty_minute.start_at


def test_the_event_list_filters_by_type_category_and_recording_status(
    client: TestClient, category_id: UUID
) -> None:
    start = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    private = _metric(start, category_id)
    private = replace(private, type=EventType.PRIVATE)
    other_category = replace(_metric(start, category_id), category_id=uuid4())
    not_recorded = _metric(
        start,
        category_id,
        recording_status=MetricRecordingStatus.NOT_RECORDED,
        participant_records=0,
        author_record=False,
        confirmations=None,
        attendance_rate_percent=None,
    )
    _seed(private, other_category, not_recorded)
    headers = _headers(client, "admin", language="ru")

    def ids(**filters: str) -> set[str]:
        response = client.get(EVENTS, headers=headers, params={**PERIOD, **filters})
        assert response.status_code == 200, response.text
        return {item["event_id"] for item in response.json()["items"]}

    assert ids(event_type="private") == {str(private.event_id)}
    assert ids(category_id=str(category_id)) == {str(private.event_id), str(not_recorded.event_id)}
    assert ids(recording_status="not_recorded") == {str(not_recorded.event_id)}
    assert ids(event_type="public", recording_status="recorded") == {str(other_category.event_id)}
    response = client.get(EVENTS, headers=headers, params={**PERIOD, "sort_key": "start_at"})
    names = {item["event_id"]: item["category"]["name"] for item in response.json()["items"]}
    assert names[str(private.event_id)] == "Настольные игры"
    assert names[str(other_category.event_id)] == "Неизвестная категория"
    not_recorded_item = next(
        item for item in response.json()["items"] if item["event_id"] == str(not_recorded.event_id)
    )
    assert not_recorded_item["attendance_rate_percent"] is None
    assert not_recorded_item["confirmations"] is None


@pytest.mark.parametrize("value", ["shared", ""])
@pytest.mark.parametrize("name", ["event_type", "recording_status", "category_id"])
def test_an_unknown_filter_value_is_refused(client: TestClient, name: str, value: str) -> None:
    response = client.get(EVENTS, headers=_headers(client), params={**PERIOD, name: value})

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_rates_sort_both_ways_with_null_rates_last_and_pages_hold(
    client: TestClient, category_id: UUID
) -> None:
    start = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    low = _metric(start, category_id, attendance_rate_percent=20, fill_rate_percent=30)
    high = _metric(start, category_id, attendance_rate_percent=90, fill_rate_percent=10)
    no_rate = _metric(start, category_id, attendance_rate_percent=None, fill_rate_percent=None)
    _seed(low, high, no_rate)
    headers = _headers(client)

    def order(**params: Any) -> list[str]:
        response = client.get(EVENTS, headers=headers, params={**PERIOD, **params})
        assert response.status_code == 200, response.text
        return [item["event_id"] for item in response.json()["items"]]

    expected_ids = [str(item.event_id) for item in (high, low, no_rate)]
    assert order(sort_key="attendance_rate_percent") == expected_ids
    assert order(sort_key="attendance_rate_percent", sorting_method="asc") == [
        str(low.event_id),
        str(high.event_id),
        str(no_rate.event_id),
    ]
    assert order(sort_key="fill_rate_percent", sorting_method="desc") == [
        str(low.event_id),
        str(high.event_id),
        str(no_rate.event_id),
    ]
    paged = client.get(
        EVENTS,
        headers=headers,
        params={**PERIOD, "sort_key": "attendance_rate_percent", "limit": 1, "page_number": 3},
    ).json()
    assert [item["event_id"] for item in paged["items"]] == [str(no_rate.event_id)]
    assert paged["pagination"] == {
        "page": 3,
        "limit": 1,
        "total_items": 3,
        "total_pages": 3,
        "has_next": False,
        "has_previous": True,
    }


def test_a_period_without_events_is_an_empty_list(
    client: TestClient,
) -> None:
    _seed(make_event_metric(start_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC)))

    response = client.get(
        EVENTS,
        headers=_headers(client),
        params={"from": "2027-01-01", "to": str(date(2027, 1, 1) + timedelta(days=10))},
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
    assert response.json()["last_recalculated_at"] is None
