"""The per-user limit of both geo operations (real Redis) and the privacy checks of BRQ-14 R7, R8
and AC8: what reaches the provider and the logs."""

import asyncio
import logging
import re
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, install_provider, new_user

pytestmark = pytest.mark.integration

SEARCH = "/v1/geo/search"
REVERSE = "/v1/geo/reverse"
PIN = {"lat": 43.2381, "lng": 76.9452}
SECRET_TEXT = "Panfilov Park"
LIMIT = 30


def test_the_31st_request_of_either_operation_is_429_with_retry_at(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = install_provider(integration_client)
    headers = headers_for(new_user(integration_client, integration_settings))
    started = datetime.now(UTC)

    for index in range(LIMIT):
        if index % 2:
            response = integration_client.get(REVERSE, params=PIN, headers=headers)
        else:
            response = integration_client.get(SEARCH, params={"q": "Abay"}, headers=headers)
        assert response.status_code == 200
    refused_search = integration_client.get(SEARCH, params={"q": "Abay"}, headers=headers)
    refused_reverse = integration_client.get(REVERSE, params=PIN, headers=headers)

    for refused in (refused_search, refused_reverse):
        body = assert_error_response(refused, status=429, error_code="RATE_LIMITED")
        retry_at = datetime.fromisoformat(body["details"]["retry_at"])
        assert 0 < (retry_at - started).total_seconds() <= 61
    # Cached answers count: the provider saw one search and one reverse only.
    assert len(provider.searches) == 1
    assert len(provider.reverses) == 1


def test_the_limit_is_per_user(integration_client: TestClient, integration_settings: Any) -> None:
    install_provider(integration_client)
    busy = headers_for(new_user(integration_client, integration_settings))
    other = headers_for(new_user(integration_client, integration_settings))
    for _ in range(LIMIT):
        integration_client.get(REVERSE, params=PIN, headers=busy)

    assert integration_client.get(REVERSE, params=PIN, headers=busy).status_code == 429
    assert integration_client.get(REVERSE, params=PIN, headers=other).status_code == 200


def test_a_guest_gets_401_not_429_and_is_not_counted(integration_client: TestClient) -> None:
    for _ in range(LIMIT + 1):
        response = integration_client.get(REVERSE, params=PIN)
        assert_error_response(response, status=401, error_code="INVALID_TOKEN")


def test_the_limit_key_holds_no_user_id(
    integration_client: TestClient, integration_settings: Any
) -> None:
    install_provider(integration_client)
    user = new_user(integration_client, integration_settings)
    integration_client.get(REVERSE, params=PIN, headers=headers_for(user))

    async def keys() -> list[str]:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=True)
        try:
            return [key async for key in redis.scan_iter(match="ratelimit:geo:user:*")]
        finally:
            await redis.aclose()

    found = asyncio.run(keys())
    assert found
    assert all(str(user.id) not in key for key in found)
    assert all(re.fullmatch(r"ratelimit:geo:user:[0-9a-f]{64}", key) for key in found)


def test_the_provider_request_and_the_logs_hold_no_identifier(
    integration_client: TestClient,
    integration_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = install_provider(integration_client)
    user = new_user(integration_client, integration_settings)
    headers = {**headers_for(user), "X-Client-Instance": "device-" + "d" * 16}

    with caplog.at_level(logging.DEBUG):
        integration_client.get(SEARCH, params={"q": SECRET_TEXT}, headers=headers)
        integration_client.get(REVERSE, params=PIN, headers=headers)

    outbound = repr((provider.searches, provider.reverses))
    # The whole outbound request of the port is text or point, language and bbox.
    assert provider.searches[0][0] == SECRET_TEXT
    assert provider.reverses == [(43.2381, 76.9452, "en")]
    forbidden = [
        str(user.id),
        user.access_token,
        user.refresh_token,
        "device-",
        "Bearer",
        "testclient",
    ]
    for value in forbidden:
        assert value not in outbound
    # Server-side records only: the HTTP client of the test harness logs its own request URL.
    log_text = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith("httpx")
    )
    assert "request_completed" in log_text
    # Search text, coordinates and every identifier of the caller stay out of the logs.
    for value in [
        SECRET_TEXT,
        SECRET_TEXT.replace(" ", "%20"),
        "43.2381",
        "76.9452",
        "lat=",
        "lng=",
    ]:
        assert value not in log_text
    for value in [str(user.id), user.access_token, user.refresh_token, "device-"]:
        assert value not in log_text
    geo_records = [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(("app.modules.geo", "app.core.integrations.fakes.geocoding"))
    ]
    assert not any("testclient" in message for message in geo_records)
