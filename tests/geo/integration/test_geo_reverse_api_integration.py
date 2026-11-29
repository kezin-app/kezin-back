"""`GET /v1/geo/reverse` through the real app, Redis and auth; the provider is the fake gazetteer
behind a recorder (a side effect outside the system boundary)."""

import asyncio
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.modules.geo.api.dependencies import reverse_geocode_use_case
from app.modules.geo.application.use_cases.reverse_geocode import ReverseGeocodeUseCase
from app.modules.geo.infrastructure.redis.redis_geo_cache_store import RedisGeoCacheStore
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, install_provider, new_user

pytestmark = pytest.mark.integration

REVERSE = "/v1/geo/reverse"
REPUBLIC_SQUARE = {"lat": 43.2381, "lng": 76.9452}
OPEN_SEA = {"lat": 0.0, "lng": 0.0}


def test_a_guest_gets_401(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(REVERSE, params=REPUBLIC_SQUARE),
        status=401,
        error_code="INVALID_TOKEN",
    )


def test_an_address_is_returned_in_the_request_language(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = install_provider(integration_client)
    user = new_user(integration_client, integration_settings)

    response = integration_client.get(
        REVERSE, params={"lat": 43.23810049, "lng": 76.94519951}, headers=headers_for(user, "kk")
    )

    assert response.status_code == 200
    assert response.json() == {
        "point": REPUBLIC_SQUARE,
        "address_text": "Республика алаңы, Алматы",
    }
    assert provider.reverses == [(43.2381, 76.9452, "kk")]


def test_nothing_found_is_200_with_a_null_address(
    integration_client: TestClient, integration_settings: Any
) -> None:
    install_provider(integration_client)
    user = new_user(integration_client, integration_settings)

    response = integration_client.get(REVERSE, params=OPEN_SEA, headers=headers_for(user))

    assert response.status_code == 200
    assert response.json() == {"point": OPEN_SEA, "address_text": None}


def test_a_repeat_and_a_five_decimal_equal_pin_are_served_from_the_cache(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = install_provider(integration_client)
    headers = headers_for(new_user(integration_client, integration_settings))

    first = integration_client.get(REVERSE, params=REPUBLIC_SQUARE, headers=headers)
    second = integration_client.get(
        REVERSE, params={"lat": 43.238103, "lng": 76.945198}, headers=headers
    )
    empty_first = integration_client.get(REVERSE, params=OPEN_SEA, headers=headers)
    empty_second = integration_client.get(REVERSE, params=OPEN_SEA, headers=headers)

    assert first.json() == second.json()
    assert empty_first.json() == empty_second.json()
    assert len(provider.reverses) == 2


def test_the_cache_is_per_language(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = install_provider(integration_client)
    user = new_user(integration_client, integration_settings)

    ru = integration_client.get(REVERSE, params=REPUBLIC_SQUARE, headers=headers_for(user, "ru"))
    en = integration_client.get(REVERSE, params=REPUBLIC_SQUARE, headers=headers_for(user, "en"))

    assert ru.json()["address_text"] != en.json()["address_text"]
    assert len(provider.reverses) == 2


def test_a_provider_failure_is_503_and_is_not_cached(
    integration_client: TestClient, integration_settings: Any
) -> None:
    install_provider(integration_client, fail=True)
    headers = headers_for(new_user(integration_client, integration_settings))

    failed = integration_client.get(REVERSE, params=REPUBLIC_SQUARE, headers=headers)

    assert_error_response(failed, status=503, error_code="MAP_PROVIDER_UNAVAILABLE")
    recovered = install_provider(integration_client)
    ok = integration_client.get(REVERSE, params=REPUBLIC_SQUARE, headers=headers)
    assert ok.status_code == 200 and ok.json()["address_text"] is not None
    assert len(recovered.reverses) == 1


def test_a_redis_failure_goes_on_to_the_provider(
    integration_client: TestClient,
    integration_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = install_provider(integration_client)
    headers = headers_for(new_user(integration_client, integration_settings))
    application: Any = integration_client.app
    # Only the geo cache loses its Redis; authentication and the limiter keep the real one.
    dead_redis = Redis.from_url("redis://127.0.0.1:1/0", decode_responses=False)
    application.dependency_overrides[reverse_geocode_use_case] = lambda: ReverseGeocodeUseCase(
        provider, RedisGeoCacheStore(dead_redis)
    )

    try:
        with caplog.at_level(logging.WARNING):
            response = integration_client.get(REVERSE, params=REPUBLIC_SQUARE, headers=headers)
    finally:
        application.dependency_overrides.pop(reverse_geocode_use_case, None)
        asyncio.run(dead_redis.aclose())
    assert response.status_code == 200
    assert response.json()["address_text"] is not None
    assert len(provider.reverses) == 1
    assert "geo_cache_unavailable" in caplog.text


@pytest.mark.parametrize(
    "params",
    [
        {"lat": 91, "lng": 76.9},
        {"lat": -90.5, "lng": 76.9},
        {"lat": 43.2, "lng": 181},
        {"lat": 43.2, "lng": -180.1},
        {"lat": 43.2},
        {"lng": 76.9},
        {"lat": "north", "lng": 76.9},
        {},
    ],
)
def test_invalid_input_is_422(
    integration_client: TestClient, integration_settings: Any, params: dict[str, Any]
) -> None:
    provider = install_provider(integration_client)
    headers = headers_for(new_user(integration_client, integration_settings))

    response = integration_client.get(REVERSE, params=params, headers=headers)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert provider.reverses == []
