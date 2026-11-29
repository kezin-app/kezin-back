"""`GET /v1/geo/search` through the real app, Redis and auth; the provider is the fake gazetteer
behind a call counter (a side effect outside the system boundary)."""

import asyncio
import logging
from typing import Any
from uuid import uuid4

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.common.integrations.geocoding import BoundingBox, GeocodingMatch
from app.core.dependencies import get_catalog_reader, get_geocoding_provider
from app.core.integrations.fakes.geocoding import FakeGeocodingProvider
from app.modules.geo.api.dependencies import search_addresses_use_case
from app.modules.geo.application.use_cases.search_addresses import SearchAddressesUseCase
from app.modules.geo.infrastructure.redis.redis_geo_cache_store import RedisGeoCacheStore
from tests.error_contract import assert_error_response
from tests.integration_helpers import SEED_CITY_ID, auth_headers, create_authenticated_user

pytestmark = pytest.mark.integration

SEARCH = "/v1/geo/search"
SECRET_TEXT = "Panfilov Park"


class CountingProvider:
    """The fake gazetteer with a record of the requests it received."""

    def __init__(self, *, fail: bool = False) -> None:
        self._inner = FakeGeocodingProvider(fail=fail)
        self.requests: list[tuple[str, str, BoundingBox | None, int]] = []

    async def search(
        self, text: str, language: str, bbox: BoundingBox | None, limit: int
    ) -> list[GeocodingMatch]:
        self.requests.append((text, language, bbox, limit))
        return await self._inner.search(text, language, bbox, limit)

    async def reverse(self, lat: float, lng: float, language: str) -> str | None:
        return await self._inner.reverse(lat, lng, language)


def _provider(client: TestClient, *, fail: bool = False) -> CountingProvider:
    provider = CountingProvider(fail=fail)
    client.app.dependency_overrides[get_geocoding_provider] = lambda: provider  # type: ignore[attr-defined]
    return provider


def _headers(client: TestClient, integration_settings: Any, language: str = "en") -> dict[str, str]:
    user = create_authenticated_user(client, integration_settings)
    return {**auth_headers(user.access_token), "Accept-Language": language}


def test_a_guest_gets_401(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(SEARCH, params={"q": "Abay"}), status=401, error_code="INVALID_TOKEN"
    )


def test_a_match_is_returned_in_the_request_language(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = _provider(integration_client)
    headers = _headers(integration_client, integration_settings, "kk")

    response = integration_client.get(SEARCH, params={"q": "республика"}, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["items"] == [
        {
            "label": "Республика алаңы",
            "kind": "poi",
            "address": {
                "text": "Республика алаңы, Алматы",
                "point": {"lat": 43.2381, "lng": 76.9452},
            },
        }
    ]
    assert body["pagination"] == {
        "page": 1,
        "limit": 10,
        "total_items": 1,
        "total_pages": 1,
        "has_next": False,
        "has_previous": False,
    }
    assert [request[1] for request in provider.requests] == ["kk"]
    # The default city's bbox biases the search.
    assert provider.requests[0][2] == (76.742048, 43.032843, 77.166726, 43.403766)


def test_an_explicit_seed_city_is_accepted(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    response = integration_client.get(
        SEARCH, params={"q": "Abay", "city_id": str(SEED_CITY_ID)}, headers=headers
    )

    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert provider.requests[0][2] is not None


def test_no_match_is_an_empty_page(
    integration_client: TestClient, integration_settings: Any
) -> None:
    _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    response = integration_client.get(SEARCH, params={"q": "zzzzzz"}, headers=headers)

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["pagination"]["total_items"] == 0


def test_limit_caps_the_items_and_the_page_size(
    integration_client: TestClient, integration_settings: Any
) -> None:
    _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    response = integration_client.get(
        SEARCH, params={"q": "almaty", "limit": 2, "sorting_method": "asc"}, headers=headers
    )

    body = response.json()
    assert len(body["items"]) == 2
    assert body["pagination"]["limit"] == 2
    assert body["pagination"]["has_next"] is True
    capped = integration_client.get(
        SEARCH, params={"q": "almaty", "limit": 100}, headers=headers
    ).json()
    assert capped["pagination"]["limit"] == 10


def test_a_page_above_1_is_empty_without_a_provider_call(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    response = integration_client.get(
        SEARCH, params={"q": "Abay", "page_number": 2}, headers=headers
    )

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["pagination"]["page"] == 2
    assert provider.requests == []


def test_a_repeat_search_is_answered_from_redis_without_the_provider(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = _provider(integration_client)
    headers = _headers(integration_client, integration_settings)
    first = integration_client.get(SEARCH, params={"q": "Abay"}, headers=headers).json()

    failing = _provider(integration_client, fail=True)
    again = integration_client.get(SEARCH, params={"q": "  abay "}, headers=headers)

    assert again.status_code == 200
    assert again.json() == first
    assert len(provider.requests) == 1 and failing.requests == []


def test_the_cache_is_keyed_without_any_user(
    integration_client: TestClient, integration_settings: Any
) -> None:
    provider = _provider(integration_client)
    first_user = _headers(integration_client, integration_settings)
    second_user = _headers(integration_client, integration_settings)

    integration_client.get(SEARCH, params={"q": "Abay"}, headers=first_user)
    integration_client.get(SEARCH, params={"q": "Abay"}, headers=second_user)

    assert len(provider.requests) == 1


def test_a_provider_failure_is_503_and_is_not_cached(
    integration_client: TestClient, integration_settings: Any
) -> None:
    _provider(integration_client, fail=True)
    headers = _headers(integration_client, integration_settings, "ru")

    failed = integration_client.get(SEARCH, params={"q": "Abay"}, headers=headers)

    assert_error_response(failed, status=503, error_code="MAP_PROVIDER_UNAVAILABLE")
    recovered = _provider(integration_client)
    ok = integration_client.get(SEARCH, params={"q": "Abay"}, headers=headers)
    assert ok.status_code == 200 and len(ok.json()["items"]) == 1
    assert len(recovered.requests) == 1


def test_a_redis_failure_goes_on_to_the_provider(
    integration_client: TestClient,
    integration_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = _provider(integration_client)
    headers = _headers(integration_client, integration_settings)
    application: Any = integration_client.app
    # Only the geo cache loses its Redis; authentication keeps the real one.
    dead_redis = Redis.from_url("redis://127.0.0.1:1/0", decode_responses=False)
    application.dependency_overrides[search_addresses_use_case] = (
        lambda catalogs=Depends(get_catalog_reader): SearchAddressesUseCase(
            provider, catalogs, RedisGeoCacheStore(dead_redis)
        )
    )

    try:
        with caplog.at_level(logging.WARNING):
            response = integration_client.get(SEARCH, params={"q": SECRET_TEXT}, headers=headers)
    finally:
        application.dependency_overrides.pop(search_addresses_use_case, None)
        asyncio.run(dead_redis.aclose())
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert len(provider.requests) == 1
    assert "geo_cache_unavailable" in caplog.text
    assert SECRET_TEXT not in caplog.text


def test_an_unknown_city_is_422_city_invalid(
    integration_client: TestClient, integration_settings: Any
) -> None:
    _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    response = integration_client.get(
        SEARCH, params={"q": "Abay", "city_id": str(uuid4())}, headers=headers
    )

    body = assert_error_response(response, status=422, error_code="CITY_INVALID")
    assert body["details"]["field_errors"][0]["field_name"] == "city_id"


@pytest.mark.parametrize(
    ("params", "error_code"),
    [
        ({"q": "Abay", "sort_key": "created_at"}, "INVALID_SORT_KEY"),
        ({"q": "a"}, "VALIDATION_FAILED"),
        ({"q": "   "}, "VALIDATION_FAILED"),
        ({"q": "x" * 201}, "VALIDATION_FAILED"),
        ({}, "VALIDATION_FAILED"),
        ({"q": "Abay", "city_id": "not-a-uuid"}, "VALIDATION_FAILED"),
        ({"q": "Abay", "page_number": 0}, "VALIDATION_FAILED"),
        ({"q": "Abay", "limit": 0}, "VALIDATION_FAILED"),
        ({"q": "Abay", "limit": 101}, "VALIDATION_FAILED"),
        ({"q": "Abay", "sorting_method": "up"}, "VALIDATION_FAILED"),
        ({"q": "Abay", "sort_key": ""}, "VALIDATION_FAILED"),
    ],
)
def test_invalid_input_is_422(
    integration_client: TestClient,
    integration_settings: Any,
    params: dict[str, Any],
    error_code: str,
) -> None:
    provider = _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    response = integration_client.get(SEARCH, params=params, headers=headers)

    assert_error_response(response, status=422, error_code=error_code)
    assert provider.requests == []


def test_default_sort_and_both_sorting_methods_are_accepted(
    integration_client: TestClient, integration_settings: Any
) -> None:
    _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    for method in ("asc", "desc"):
        response = integration_client.get(
            SEARCH,
            params={"q": "Abay", "sort_key": "relevance", "sorting_method": method},
            headers=headers,
        )
        assert response.status_code == 200


def test_the_search_text_is_not_logged(
    integration_client: TestClient,
    integration_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _provider(integration_client)
    headers = _headers(integration_client, integration_settings)

    with caplog.at_level(logging.DEBUG):
        integration_client.get(SEARCH, params={"q": SECRET_TEXT}, headers=headers)
        integration_client.get(
            SEARCH, params={"q": SECRET_TEXT, "city_id": str(uuid4())}, headers=headers
        )

    assert "request_completed" in caplog.text
    assert SECRET_TEXT not in caplog.text
    assert SECRET_TEXT.replace(" ", "%20") not in caplog.text
