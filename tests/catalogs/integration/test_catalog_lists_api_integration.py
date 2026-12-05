"""`GET /v1/catalogs/cities` and `/languages` through the real app, the migrated tables and
Redis: guest access, localization, sorting, pagination and the guest rate limit."""

from collections.abc import Generator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.error_contract import assert_error_response
from tests.integration_helpers import prefill_guest_limit, run_db_operation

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
    prefill_guest_limit()
    statuses = [
        integration_client.get(LANGUAGES, headers={"X-Client-Instance": INSTANCE}).status_code
    ]

    rejected = integration_client.get(
        CITIES, headers={"X-Client-Instance": INSTANCE, "Accept-Language": "en"}
    )

    assert statuses == [200]
    body = assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    assert "retry_at" in body["details"]


def test_the_openapi_document_declares_anonymous_and_bearer_access(
    integration_client: TestClient,
) -> None:
    paths = integration_client.get("/openapi.json").json()["paths"]

    for path in (CITIES, LANGUAGES):
        assert paths[path]["get"]["security"] == [{}, {"UserBearer": []}]


def _districts(city_id: str | UUID = ALMATY_ID) -> str:
    return f"/v1/catalogs/cities/{city_id}/districts"


@pytest.fixture()
def extra_districts() -> Generator[dict[str, UUID]]:
    """An archived and an extra active district in Almaty, plus an archived city with one
    district; catalog tables are exempt from the per-test reset, so they are removed."""
    ids = {"archived": uuid4(), "extra": uuid4(), "city": uuid4(), "in_city": uuid4()}
    boundary = (
        "CAST(ST_Multi(ST_MakeEnvelope(10, 20, 11, 21, 4326)) AS geography), "
        "CAST(ST_SetSRID(ST_MakePoint(10.5, 20.5), 4326) AS geography)"
    )
    _insert_city(ids["city"], "test-gone", "Gone", position=9, state="archived")
    for key, city, slug, state, position in (
        ("archived", UUID(ALMATY_ID), "test-archived-district", "archived", 0),
        ("extra", UUID(ALMATY_ID), "test-zzz", "active", 99),
        ("in_city", ids["city"], "test-in-gone", "active", 0),
    ):
        _execute(
            "INSERT INTO catalog_districts (id, city_id, slug, name_ru, name_kk, name_en, boundary, "
            f"center, position, state) VALUES (:id, :city, :slug, :slug, :slug, :slug, {boundary}, "
            ":position, :state)",
            id=ids[key],
            city=city,
            slug=slug,
            position=position,
            state=state,
        )
    try:
        yield ids
    finally:
        _execute(
            "DELETE FROM catalog_districts WHERE id IN (:a, :b, :c)",
            a=ids["archived"],
            b=ids["extra"],
            c=ids["in_city"],
        )
        _execute("DELETE FROM catalog_cities WHERE id = :id", id=ids["city"])


def test_a_guest_reads_the_districts_of_almaty_by_name(integration_client: TestClient) -> None:
    response = integration_client.get(_districts(), headers={"Accept-Language": "en"})

    assert response.status_code == 200
    body = response.json()
    names = [district["name"] for district in body["items"]]
    assert len(names) == 8
    assert names == sorted(names)
    first = body["items"][0]
    assert set(first) == {"id", "city_id", "slug", "name", "center"}
    assert first["city_id"] == ALMATY_ID
    assert set(first["center"]) == {"lat", "lng"}
    assert 43.0 < first["center"]["lat"] < 43.5 and 76.7 < first["center"]["lng"] < 77.2
    assert body["pagination"]["total_items"] == 8


@pytest.mark.parametrize(
    ("language", "name"),
    [
        ("ru", "Алмалинский район"),
        ("kk", "Алмалы ауданы"),
        ("en", "Almaly District"),
        ("de", "Алмалинский район"),
        (None, "Алмалинский район"),
    ],
)
def test_the_district_name_follows_accept_language(
    integration_client: TestClient, language: str | None, name: str
) -> None:
    headers = {} if language is None else {"Accept-Language": language}

    items = integration_client.get(_districts(), headers=headers).json()["items"]

    assert {district["slug"]: district["name"] for district in items}["almaly"] == name


def test_districts_sort_by_position_and_reverse(integration_client: TestClient) -> None:
    ascending = integration_client.get(_districts(), params={"sort_key": "position"}).json()
    descending = integration_client.get(
        _districts(), params={"sort_key": "position", "sorting_method": "desc"}
    ).json()

    slugs = [district["slug"] for district in ascending["items"]]
    assert slugs[:3] == ["alatau", "almaly", "auezov"]
    assert [district["slug"] for district in descending["items"]] == slugs[::-1]


def test_archived_districts_are_not_listed_or_counted(
    integration_client: TestClient, extra_districts: dict[str, UUID]
) -> None:
    body = integration_client.get(_districts(), params={"sort_key": "position"}).json()

    slugs = [district["slug"] for district in body["items"]]
    assert "test-archived-district" not in slugs
    assert slugs[-1] == "test-zzz"
    assert body["pagination"]["total_items"] == 9


def test_districts_are_paginated(integration_client: TestClient) -> None:
    second = integration_client.get(_districts(), params={"limit": 3, "page_number": 3}).json()

    assert len(second["items"]) == 2
    assert second["pagination"] == {
        "page": 3,
        "limit": 3,
        "total_items": 8,
        "total_pages": 3,
        "has_next": False,
        "has_previous": True,
    }


def test_an_unknown_city_is_city_not_found(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(_districts(uuid4())), status=404, error_code="CITY_NOT_FOUND"
    )


def test_an_archived_city_is_city_not_found(
    integration_client: TestClient, extra_districts: dict[str, UUID]
) -> None:
    assert_error_response(
        integration_client.get(_districts(extra_districts["city"])),
        status=404,
        error_code="CITY_NOT_FOUND",
    )


def test_a_district_list_with_an_unknown_sort_key_is_invalid_sort_key(
    integration_client: TestClient,
) -> None:
    assert_error_response(
        integration_client.get(_districts(), params={"sort_key": "created_at"}),
        status=422,
        error_code="INVALID_SORT_KEY",
    )


def test_a_malformed_city_id_is_a_validation_error(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(_districts("not-a-uuid")),
        status=422,
        error_code="VALIDATION_FAILED",
    )


def test_a_bearer_token_is_accepted_on_the_district_list(integration_client: TestClient) -> None:
    response = integration_client.get(_districts(), headers={"Authorization": "Bearer not-a-token"})

    assert response.status_code == 200


def test_the_district_list_is_guest_rate_limited(integration_client: TestClient) -> None:
    headers = {"X-Client-Instance": "synthetic-instance-0002"}
    prefill_guest_limit()
    statuses = [integration_client.get(_districts(), headers=headers).status_code]

    rejected = integration_client.get(_districts(), headers=headers)

    assert statuses == [200]
    assert_error_response(rejected, status=429, error_code="RATE_LIMITED")


def test_the_openapi_document_declares_the_district_operation(
    integration_client: TestClient,
) -> None:
    operation = integration_client.get("/openapi.json").json()["paths"][
        "/v1/catalogs/cities/{city_id}/districts"
    ]["get"]

    assert operation["operationId"] == "catalogs_list_districts"
    assert operation["security"] == [{}, {"UserBearer": []}]
    sort_key = next(p for p in operation["parameters"] if p["name"] == "sort_key")
    assert sort_key["schema"]["default"] == "name"


@pytest.mark.parametrize("language", ["ru", "kk", "en"])
def test_name_sorting_reverses_in_every_language(
    integration_client: TestClient, language: str
) -> None:
    headers = {"Accept-Language": language}

    ascending = integration_client.get(_districts(), headers=headers).json()["items"]
    descending = integration_client.get(
        _districts(), params={"sorting_method": "desc"}, headers=headers
    ).json()["items"]

    assert [d["slug"] for d in descending] == [d["slug"] for d in ascending][::-1]


def test_the_openapi_city_id_is_a_required_uuid_path_parameter(
    integration_client: TestClient,
) -> None:
    operation = integration_client.get("/openapi.json").json()["paths"][
        "/v1/catalogs/cities/{city_id}/districts"
    ]["get"]

    city_id = next(p for p in operation["parameters"] if p["name"] == "city_id")
    assert city_id["in"] == "path" and city_id["required"] is True
    assert city_id["schema"]["format"] == "uuid"
