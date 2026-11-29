"""`GET /v1/catalogs/cities` and `/languages` through the real app, the migrated tables and
Redis: guest access, localization, sorting, pagination and the guest rate limit."""

from collections.abc import Generator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.error_contract import assert_error_response
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

CITIES = "/v1/catalogs/cities"
LANGUAGES = "/v1/catalogs/languages"
ALMATY_ID = "2a28dc09-fb56-53ec-ad97-5bca5d84256a"
INSTANCE = "synthetic-instance-0001"


def _execute(statement: str, **params: Any) -> None:
    async def operation(session: Any) -> None:
        await session.execute(text(statement), params)
        await session.commit()

    run_db_operation(operation)


def _insert_city(city_id: UUID, slug: str, name: str, *, position: int, state: str) -> None:
    _execute(
        "INSERT INTO catalog_cities (id, slug, name_ru, name_kk, name_en, center, bbox, position, "
        "state) VALUES (:id, :slug, :ru, :kk, :en, "
        "CAST(ST_SetSRID(ST_MakePoint(10.5, 20.25), 4326) AS geography), "
        "CAST(ST_MakeEnvelope(10, 20, 11, 21, 4326) AS geography), :position, :state)",
        id=city_id,
        slug=slug,
        ru=f"{name} ru",
        kk=f"{name} kk",
        en=f"{name} en",
        position=position,
        state=state,
    )


@pytest.fixture()
def extra_cities() -> Generator[dict[str, UUID]]:
    """Two more cities: `aktau` (position 5) and an archived one; catalog tables are exempt from
    the per-test reset, so they are removed."""
    ids = {"aktau": uuid4(), "archived": uuid4()}
    _insert_city(ids["aktau"], "test-aktau", "Aktau", position=5, state="active")
    _insert_city(ids["archived"], "test-archived", "Archived", position=1, state="archived")
    try:
        yield ids
    finally:
        _execute(
            "DELETE FROM catalog_cities WHERE id IN (:a, :b)", a=ids["aktau"], b=ids["archived"]
        )


def test_a_guest_reads_the_cities_with_the_default_flag_and_centre(
    integration_client: TestClient,
) -> None:
    response = integration_client.get(CITIES, headers={"Accept-Language": "en"})

    assert response.status_code == 200
    body = response.json()
    assert body["items"] == [
        {
            "id": ALMATY_ID,
            "slug": "almaty",
            "name": "Almaty",
            "is_default": True,
            "center": body["items"][0]["center"],
        }
    ]
    centre = body["items"][0]["center"]
    assert set(centre) == {"lat", "lng"}
    assert 43.0 < centre["lat"] < 43.5 and 76.7 < centre["lng"] < 77.2
    assert body["pagination"] == {
        "page": 1,
        "limit": 20,
        "total_items": 1,
        "total_pages": 1,
        "has_next": False,
        "has_previous": False,
    }


@pytest.mark.parametrize(
    ("language", "name"),
    [("ru", "Алматы"), ("kk", "Алматы"), ("en", "Almaty"), ("de", "Алматы"), (None, "Алматы")],
)
def test_the_name_follows_accept_language(
    integration_client: TestClient, language: str | None, name: str
) -> None:
    headers = {} if language is None else {"Accept-Language": language}

    response = integration_client.get(CITIES, headers=headers)

    assert [city["name"] for city in response.json()["items"]] == [name]


def test_a_bearer_token_is_accepted_but_never_required(integration_client: TestClient) -> None:
    for path in (CITIES, LANGUAGES):
        assert integration_client.get(path).status_code == 200
        assert (
            integration_client.get(
                path, headers={"Authorization": "Bearer not-a-token"}
            ).status_code
            == 200
        )


def test_no_boundary_bounding_box_or_state_is_served(integration_client: TestClient) -> None:
    city = integration_client.get(CITIES).json()["items"][0]

    assert set(city) == {"id", "slug", "name", "is_default", "center"}


def test_archived_cities_are_not_listed_and_sorting_applies(
    integration_client: TestClient, extra_cities: dict[str, UUID]
) -> None:
    by_position = integration_client.get(CITIES, headers={"Accept-Language": "en"}).json()
    by_name_desc = integration_client.get(
        CITIES,
        params={"sort_key": "name", "sorting_method": "desc"},
        headers={"Accept-Language": "en"},
    ).json()
    by_position_desc = integration_client.get(
        CITIES, params={"sorting_method": "desc"}, headers={"Accept-Language": "en"}
    ).json()

    assert [city["slug"] for city in by_position["items"]] == ["almaty", "test-aktau"]
    assert [city["name"] for city in by_name_desc["items"]] == ["Almaty", "Aktau en"]
    assert [city["slug"] for city in by_position_desc["items"]] == ["test-aktau", "almaty"]
    assert by_position["pagination"]["total_items"] == 2
    assert str(extra_cities["archived"]) not in {city["id"] for city in by_position["items"]}


def test_cities_are_paginated(
    integration_client: TestClient, extra_cities: dict[str, UUID]
) -> None:
    second = integration_client.get(CITIES, params={"limit": 1, "page_number": 2}).json()

    assert [city["slug"] for city in second["items"]] == ["test-aktau"]
    assert second["pagination"] == {
        "page": 2,
        "limit": 1,
        "total_items": 2,
        "total_pages": 2,
        "has_next": False,
        "has_previous": True,
    }


@pytest.mark.parametrize("path", [CITIES, LANGUAGES])
def test_an_unknown_sort_key_is_invalid_sort_key(integration_client: TestClient, path: str) -> None:
    assert_error_response(
        integration_client.get(path, params={"sort_key": "created_at"}),
        status=422,
        error_code="INVALID_SORT_KEY",
    )


def test_out_of_range_paging_is_a_validation_error(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(CITIES, params={"limit": 101}),
        status=422,
        error_code="VALIDATION_FAILED",
    )


def test_languages_are_localized_in_the_decided_order(integration_client: TestClient) -> None:
    response = integration_client.get(LANGUAGES, headers={"Accept-Language": "ru"})

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"code": "kk", "name": "Казахский"},
            {"code": "ru", "name": "Русский"},
            {"code": "en", "name": "Английский"},
            {"code": "other", "name": "Другой"},
        ],
        "pagination": {
            "page": 1,
            "limit": 20,
            "total_items": 4,
            "total_pages": 1,
            "has_next": False,
            "has_previous": False,
        },
    }


def test_the_sixty_first_guest_request_is_rate_limited(integration_client: TestClient) -> None:
    statuses = [
        integration_client.get(LANGUAGES, headers={"X-Client-Instance": INSTANCE}).status_code
        for _ in range(60)
    ]

    rejected = integration_client.get(
        CITIES, headers={"X-Client-Instance": INSTANCE, "Accept-Language": "en"}
    )

    assert statuses == [200] * 60
    body = assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    assert "retry_at" in body["details"]


def test_the_openapi_document_declares_anonymous_and_bearer_access(
    integration_client: TestClient,
) -> None:
    paths = integration_client.get("/openapi.json").json()["paths"]

    for path in (CITIES, LANGUAGES):
        assert paths[path]["get"]["security"] == [{}, {"UserBearer": []}]
