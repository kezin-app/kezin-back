"""`admin_analytics_get_funnel` and `admin_analytics_list_counters` through the real app and the
migrated `analytics_daily_counters` table (story 22-9; BRQ-14 4.1, S4 step 3, R13, AC11, AC14;
BRQ-13 R14): sums per day and in total with the platform, category and event-type filters,
the counter rows with their filters, sort keys and paging, the 400-day rule and the role check
(support 403). Rows are seeded directly: ingest (22-2) and the attend counter (22-3) fill the
table in production."""

from collections.abc import Generator
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import DailyCounterModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

FUNNEL = "/v1/admin/analytics/funnel"
COUNTERS = "/v1/admin/analytics/counters"
PERIOD = {"from": "2026-11-01", "to": "2026-11-30"}
CATEGORY_A = UUID("00000000-0000-4000-8000-00000000000a")
CATEGORY_B = UUID("00000000-0000-4000-8000-00000000000b")
WRITTEN_AT = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
NOV_2 = date(2026, 11, 2)
NOV_3 = date(2026, 11, 3)

# (day, name, platform, app_version, screen, category_id, event_type, count)
ROWS: list[tuple[date, str, str | None, str | None, str | None, UUID | None, str | None, int]] = [
    (NOV_2, "event_view", "ios", "1.2.0", "event_page", CATEGORY_A, "public", 10),
    (NOV_2, "event_view", "android", "1.2.0", "event_page", CATEGORY_A, "public", 5),
    (NOV_2, "join", "ios", "1.2.0", None, CATEGORY_A, "public", 3),
    (NOV_2, "confirm", "ios", "1.2.0", None, CATEGORY_B, "private", 2),
    (NOV_2, "attend", None, None, None, CATEGORY_A, "public", 1),
    (NOV_3, "event_view", "web", None, "event_page", CATEGORY_B, "private", 4),
    (NOV_3, "screen_view", "ios", "1.2.0", "feed", None, None, 50),
    (date(2026, 10, 31), "event_view", "ios", "1.2.0", "event_page", CATEGORY_A, "public", 99),
    (date(2026, 12, 1), "join", "ios", "1.2.0", None, CATEGORY_A, "public", 77),
]


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _headers(client: TestClient, role: str = "moderator") -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200, response.text
    return auth_headers(response.json()["access_token"])


def _seed() -> None:
    async def operation(session: Any) -> None:
        for day, name, platform, version, screen, category, event_type, count in ROWS:
            session.add(
                DailyCounterModel(
                    day=day,
                    name=name,
                    platform=platform,
                    app_version=version,
                    screen=screen,
                    category_id=category,
                    event_type=event_type,
                    count=count,
                    updated_at=WRITTEN_AT,
                )
            )
            await session.flush()
        await session.commit()

    run_db_operation(operation)


def _steps(view: int = 0, join: int = 0, confirm: int = 0, attend: int = 0) -> dict[str, int]:
    return {"view": view, "join": join, "confirm": confirm, "attend": attend}


def test_the_funnel_sums_its_four_counters_per_day_and_in_total(client: TestClient) -> None:
    _seed()

    response = client.get(FUNNEL, headers=_headers(client), params=PERIOD)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAnalyticsFunnelResponse")
    assert body == {
        "from": "2026-11-01",
        "to": "2026-11-30",
        "totals": _steps(view=19, join=3, confirm=2, attend=1),
        "days": [
            {"day": "2026-11-02", "steps": _steps(view=15, join=3, confirm=2, attend=1)},
            {"day": "2026-11-03", "steps": _steps(view=4)},
        ],
    }


@pytest.mark.parametrize(
    ("params", "totals", "days"),
    [
        (
            {"platform": "ios"},
            _steps(view=10, join=3, confirm=2),
            ["2026-11-02"],
        ),
        (
            {"category_id": str(CATEGORY_A)},
            _steps(view=15, join=3, attend=1),
            ["2026-11-02"],
        ),
        (
            {"event_type": "private"},
            _steps(view=4, confirm=2),
            ["2026-11-02", "2026-11-03"],
        ),
        (
            {"platform": "android", "category_id": str(CATEGORY_A), "event_type": "public"},
            _steps(view=5),
            ["2026-11-02"],
        ),
    ],
)
def test_the_funnel_filters_by_platform_category_and_event_type(
    client: TestClient, params: dict[str, str], totals: dict[str, int], days: list[str]
) -> None:
    _seed()

    response = client.get(FUNNEL, headers=_headers(client), params={**PERIOD, **params})

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "AdminAnalyticsFunnelResponse")
    assert response.json()["totals"] == totals
    assert [item["day"] for item in response.json()["days"]] == days


def test_a_period_without_counters_is_an_empty_funnel(client: TestClient) -> None:
    _seed()

    response = client.get(
        FUNNEL, headers=_headers(client), params={"from": "2026-09-01", "to": "2026-09-30"}
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "from": "2026-09-01",
        "to": "2026-09-30",
        "totals": _steps(),
        "days": [],
    }


def test_the_counters_list_the_rows_of_the_period_newest_day_first(client: TestClient) -> None:
    _seed()

    response = client.get(COUNTERS, headers=_headers(client), params=PERIOD)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAnalyticsCounterPageResponse")
    assert [(item["day"], item["name"]) for item in body["items"]] == [
        ("2026-11-03", "event_view"),
        ("2026-11-03", "screen_view"),
        ("2026-11-02", "attend"),
        ("2026-11-02", "confirm"),
        ("2026-11-02", "event_view"),
        ("2026-11-02", "event_view"),
        ("2026-11-02", "join"),
    ]
    assert body["pagination"]["total_items"] == 7
    assert body["items"][2] == {
        "day": "2026-11-02",
        "name": "attend",
        "platform": None,
        "app_version": None,
        "screen": None,
        "category_id": str(CATEGORY_A),
        "event_type": "public",
        "count": 1,
    }


def test_the_counters_sort_by_count_both_ways_and_pages_hold(client: TestClient) -> None:
    _seed()
    headers = _headers(client)

    def counts(**params: Any) -> list[int]:
        response = client.get(COUNTERS, headers=headers, params={**PERIOD, **params})
        assert response.status_code == 200, response.text
        return [item["count"] for item in response.json()["items"]]

    assert counts(sort_key="count", sorting_method="asc") == [1, 2, 3, 4, 5, 10, 50]
    assert counts(sort_key="count") == [50, 10, 5, 4, 3, 2, 1]
    assert counts(sort_key="day", sorting_method="asc", limit=2) == [1, 2]
    paged = client.get(
        COUNTERS,
        headers=headers,
        params={**PERIOD, "sort_key": "count", "limit": 3, "page_number": 3},
    ).json()
    assert [item["count"] for item in paged["items"]] == [1]
    assert paged["pagination"] == {
        "page": 3,
        "limit": 3,
        "total_items": 7,
        "total_pages": 3,
        "has_next": False,
        "has_previous": True,
    }


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"name": "join"}, [("2026-11-02", "join", 3)]),
        (
            {"platform": "ios"},
            [
                ("2026-11-03", "screen_view", 50),
                ("2026-11-02", "confirm", 2),
                ("2026-11-02", "event_view", 10),
                ("2026-11-02", "join", 3),
            ],
        ),
        ({"name": "attend", "platform": "ios"}, []),
    ],
)
def test_the_counters_filter_by_name_and_platform(
    client: TestClient, params: dict[str, str], expected: list[tuple[str, str, int]]
) -> None:
    _seed()

    response = client.get(COUNTERS, headers=_headers(client), params={**PERIOD, **params})

    assert response.status_code == 200, response.text
    assert [
        (item["day"], item["name"], item["count"]) for item in response.json()["items"]
    ] == expected
    assert response.json()["pagination"]["total_items"] == len(expected)


@pytest.mark.parametrize("path", [FUNNEL, COUNTERS])
@pytest.mark.parametrize(
    ("first", "last"),
    [("2026-12-02", "2026-12-01"), ("2026-01-01", "2027-02-06")],
)
def test_a_period_ending_before_it_starts_or_over_400_days_is_refused(
    client: TestClient, path: str, first: str, last: str
) -> None:
    response = client.get(path, headers=_headers(client), params={"from": first, "to": last})

    assert_error_response(response, status=422, error_code="ANALYTICS_RANGE_INVALID")


@pytest.mark.parametrize("path", [FUNNEL, COUNTERS])
def test_a_period_of_exactly_400_days_is_accepted(client: TestClient, path: str) -> None:
    response = client.get(
        path, headers=_headers(client), params={"from": "2026-01-01", "to": "2027-02-05"}
    )

    assert response.status_code == 200, response.text


@pytest.mark.parametrize(
    ("path", "params"),
    [
        (FUNNEL, {}),
        (FUNNEL, {"from": "2026-11-01"}),
        (FUNNEL, {**PERIOD, "platform": "linux"}),
        (FUNNEL, {**PERIOD, "event_type": "shared"}),
        (FUNNEL, {**PERIOD, "category_id": "not-a-uuid"}),
        (COUNTERS, {}),
        (COUNTERS, {"from": "", "to": "2026-11-30"}),
        (COUNTERS, {**PERIOD, "name": "page_view"}),
        (COUNTERS, {**PERIOD, "platform": ""}),
        (COUNTERS, {**PERIOD, "limit": 0}),
        (COUNTERS, {**PERIOD, "limit": 101}),
        (COUNTERS, {**PERIOD, "page_number": 0}),
        (COUNTERS, {**PERIOD, "sorting_method": "up"}),
        (COUNTERS, {**PERIOD, "sort_key": ""}),
    ],
)
def test_missing_or_malformed_query_values_are_refused(
    client: TestClient, path: str, params: dict[str, Any]
) -> None:
    response = client.get(path, headers=_headers(client), params=params)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


@pytest.mark.parametrize("sort_key", ["screen", "name", "updated_at"])
def test_a_sort_key_outside_the_contract_is_refused(client: TestClient, sort_key: str) -> None:
    response = client.get(
        COUNTERS, headers=_headers(client), params={**PERIOD, "sort_key": sort_key}
    )

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


@pytest.mark.parametrize("path", [FUNNEL, COUNTERS])
def test_support_is_refused_and_the_three_reader_roles_read(client: TestClient, path: str) -> None:
    refused = client.get(path, headers=_headers(client, "support"), params=PERIOD)

    assert_error_response(refused, status=403, error_code="FORBIDDEN")
    for role in ("moderator", "admin", "super_admin"):
        assert client.get(path, headers=_headers(client, role), params=PERIOD).status_code == 200


@pytest.mark.parametrize("path", [FUNNEL, COUNTERS])
def test_an_anonymous_request_is_refused(client: TestClient, path: str) -> None:
    response = client.get(path, params=PERIOD)

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
