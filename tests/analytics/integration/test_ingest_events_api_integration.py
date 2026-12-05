"""`analytics_ingest_events` through the real app and the migrated table (story 22-2; BRQ-14
S4 steps 1-4, R10, R11, A9, A10, A11, AC10-AC13; Q-ANALYTICS-1, Q-ANALYTICS-2; D-26)."""

import logging
import re
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.api.dependencies import get_ingest_rate_gate
from app.modules.analytics.domain.rules.ingest_batch import (
    INGEST_LIMIT,
    INGEST_WINDOW,
    almaty_day,
)
from app.modules.analytics.infrastructure.integrations.memory_batch_rate_gate import (
    MemoryBatchRateGate,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import DailyCounterModel
from tests.error_contract import assert_error_response
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

URL = "/v1/analytics/events"
CATEGORY = "7a1e0d3c-5b2f-4c8e-9a61-3f2d8b4c1e90"
HEADERS = {"X-Client-Platform": "android", "X-App-Version": "3.4.5"}


def _hour(hours_back: int = 1) -> datetime:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    return now - timedelta(hours=hours_back)


def _item(name: str = "event_view", **overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "name": name,
        "hour": _hour().isoformat(),
        "screen": None,
        "category_id": None,
        "event_type": None,
        "count": 1,
    }
    item.update(overrides)
    return item


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    gate = MemoryBatchRateGate(limit=INGEST_LIMIT, window=INGEST_WINDOW)
    integration_client.app.dependency_overrides[get_ingest_rate_gate] = lambda: gate
    yield integration_client
    integration_client.app.dependency_overrides.pop(get_ingest_rate_gate, None)


def _rows() -> list[dict[str, Any]]:
    async def read(session: AsyncSession) -> list[dict[str, Any]]:
        result = await session.execute(select(DailyCounterModel).order_by(DailyCounterModel.id))
        return [
            {
                "day": row.day,
                "name": row.name,
                "platform": row.platform,
                "app_version": row.app_version,
                "screen": row.screen,
                "category_id": str(row.category_id) if row.category_id else None,
                "event_type": row.event_type,
                "count": row.count,
            }
            for row in result.scalars()
        ]

    return run_db_operation(read)


def _row_count() -> int:
    async def count(session: AsyncSession) -> int:
        return (
            await session.execute(select(func.count()).select_from(DailyCounterModel))
        ).scalar_one()

    return run_db_operation(count)


def test_a_batch_without_identity_headers_adds_daily_sums_and_answers_204(client) -> None:
    batch = {
        "events": [
            _item("screen_view", screen="guest_feed", count=4),
            _item("screen_view", screen="guest_feed", count=3),
            _item("event_view", category_id=CATEGORY, event_type="public", count=2),
            _item("share_opened"),
        ]
    }

    first = client.post(URL, json=batch, headers=HEADERS)
    second = client.post(URL, json={"events": [_item("share_opened", count=5)]}, headers=HEADERS)

    assert (first.status_code, first.content) == (204, b"")
    assert second.status_code == 204
    day = almaty_day(_hour())
    common = {"day": day, "platform": "android", "app_version": "3.4.5"}
    expected = [
        {
            **common,
            "name": "screen_view",
            "screen": "guest_feed",
            "category_id": None,
            "event_type": None,
            "count": 7,
        },
        {
            **common,
            "name": "event_view",
            "screen": None,
            "category_id": CATEGORY,
            "event_type": "public",
            "count": 2,
        },
        {
            **common,
            "name": "share_opened",
            "screen": None,
            "category_id": None,
            "event_type": None,
            "count": 6,
        },
    ]
    assert sorted(_rows(), key=repr) == sorted(expected, key=repr)


def test_platform_and_version_headers_are_optional(client) -> None:
    response = client.post(URL, json={"events": [_item("create")]})

    assert response.status_code == 204
    [row] = _rows()
    assert (row["platform"], row["app_version"]) == (None, None)


def test_an_authorization_header_is_ignored(client) -> None:
    response = client.post(
        URL,
        json={"events": [_item("publish")]},
        headers={**HEADERS, "Authorization": "Bearer not-a-token", "X-Client-Instance": "x" * 32},
    )

    assert response.status_code == 204


@pytest.mark.parametrize(
    "bad_item",
    [
        _item("screen_view", screen="feed", hour=(_hour(0) + timedelta(hours=1)).isoformat()),
        _item(hour=_hour(49).isoformat()),
        _item(hour=(_hour() + timedelta(minutes=30)).isoformat()),
        _item("join", screen="feed"),
    ],
)
def test_a_batch_breaking_a_rule_changes_nothing(client, bad_item: dict[str, Any]) -> None:
    response = client.post(URL, json={"events": [_item(), bad_item]}, headers=HEADERS)

    body = assert_error_response(response, status=422, error_code="ANALYTICS_BATCH_INVALID")
    assert body["details"]["field_errors"][0]["field_name"].startswith("events.1.")
    assert _row_count() == 0


@pytest.mark.parametrize(
    "batch",
    [
        {"events": [_item("attend")]},
        {"events": [_item(user_id="2b1d")]},
        {"events": [_item()], "device_id": "abc"},
        {"events": [_item(count=0)]},
        {"events": [_item(count=101)]},
        {"events": []},
        {"events": [_item() for _ in range(101)]},
        {"events": [_item("screen_view", screen="Event/123")]},
    ],
)
def test_a_batch_outside_the_schema_changes_nothing(client, batch: dict[str, Any]) -> None:
    response = client.post(URL, json=batch, headers=HEADERS)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _row_count() == 0


def test_an_unknown_platform_is_refused(client) -> None:
    response = client.post(URL, json={"events": [_item()]}, headers={"X-Client-Platform": "tv"})

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_the_61st_batch_of_one_address_within_a_minute_is_rate_limited(client) -> None:
    for _ in range(INGEST_LIMIT):
        assert client.post(URL, json={"events": [_item()]}).status_code == 204

    refused = client.post(URL, json={"events": [_item()]})

    body = assert_error_response(refused, status=429, error_code="RATE_LIMITED")
    assert body["details"]["retry_at"]
    assert _rows()[0]["count"] == INGEST_LIMIT


def test_an_invalid_body_is_counted_against_the_limit_before_validation(client) -> None:
    for _ in range(INGEST_LIMIT):
        client.post(URL, json={"events": []})

    refused = client.post(URL, json={"events": []})

    assert_error_response(refused, status=429, error_code="RATE_LIMITED")


def test_logs_hold_no_address_body_or_counter_value(client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    ok = {"events": [_item("screen_view", screen="guest_feed", count=37, category_id=CATEGORY)]}
    bad = {"events": [_item("join", screen="secret_screen", count=59)]}

    assert client.post(URL, json=ok, headers=HEADERS).status_code == 204
    assert client.post(URL, json=bad, headers=HEADERS).status_code == 422
    assert client.post(URL, json={"events": [_item(nickname="zz")]}).status_code == 422

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "request_completed" in text
    # Field names may be logged (logging.md); values, the address and the body never are.
    for forbidden in ("testclient", "guest_feed", "secret_screen", CATEGORY, '"zz"', "'zz'"):
        assert forbidden not in text, forbidden
    for count in ("37", "59"):
        assert re.search(rf"(?<![\w.]){count}(?![\w.])", text) is None, count


def test_the_served_operation_declares_no_identity_header(client) -> None:
    operation = client.app.openapi()["paths"][URL]["post"]

    names = {parameter.get("name") for parameter in operation.get("parameters", [])}
    assert "X-Client-Instance" not in names and "Authorization" not in names
    assert operation.get("security", []) == []


def test_a_too_long_app_version_is_refused_without_a_write(client) -> None:
    response = client.post(
        URL, json={"events": [_item()]}, headers={"X-App-Version": "12345678901.12345678901.1"}
    )

    assert_error_response(response, status=422, error_code="ANALYTICS_BATCH_INVALID")
    assert _row_count() == 0
