"""`GET /v1/catalogs/categories` through the real app, the migrated tables and Redis: guest
access, localization, sorting, popularity through a fake `EventActivityReader`, pagination and
the guest rate limit. The category list is product-owner data (Q-E4-1), so the tests insert
their own rows (slug prefix `test-`) and remove them; nothing assumes the file is empty."""

from collections.abc import Generator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.dependencies import get_event_activity_reader
from tests.error_contract import assert_error_response
from tests.integration_helpers import prefill_guest_limit, run_db_operation

pytestmark = pytest.mark.integration

CATEGORIES = "/v1/catalogs/categories"
ALMATY_ID = "2a28dc09-fb56-53ec-ad97-5bca5d84256a"
INSTANCE = "synthetic-instance-0003"
# slug, ru, kk, en, position, state. Position order: test-chess, test-hiking, test-jazz.
ROWS = [
    ("test-jazz", "Джаз", "Джаз қ", "Jazz", 910, "active"),
    ("test-chess", "Шахматы", "Шахмат", "Chess", 900, "active"),
    ("test-hiking", "Походы", "Жорық", "Hiking", 905, "active"),
    ("test-old", "Старое", "Ескі", "Old", 901, "archived"),
]


def _execute(statement: str, **params: Any) -> None:
    async def operation(session: Any) -> None:
        await session.execute(text(statement), params)
        await session.commit()

    run_db_operation(operation)


@pytest.fixture()
def categories() -> Generator[dict[str, UUID]]:
    """Three active categories and an archived one; catalog tables are exempt from the per-test
    reset, so they are removed."""
    ids = {slug: uuid4() for slug, *_ in ROWS}
    for slug, ru, kk, en, position, state in ROWS:
        _execute(
            "INSERT INTO catalog_categories (id, slug, name_ru, name_kk, name_en, position, state) "
            "VALUES (:id, :slug, :ru, :kk, :en, :position, :state)",
            id=ids[slug],
            slug=slug,
            ru=ru,
            kk=kk,
            en=en,
            position=position,
            state=state,
        )
    try:
        yield ids
    finally:
        _execute("DELETE FROM catalog_categories WHERE slug LIKE 'test-%'")


class _FakeActivity:
    """Counts of upcoming Published Public Events by category, as the events port will give."""

    def __init__(self, counts: dict[UUID, int]) -> None:
        self.counts = counts
        self.cities: list[UUID] = []

    async def count_upcoming_public_events_by_place(self, place_ids: Any) -> dict[UUID, int]:
        return {}

    async def count_upcoming_public_events_by_category(self, city_id: UUID) -> dict[UUID, int]:
        self.cities.append(city_id)
        return self.counts


@pytest.fixture()
def activity(
    integration_client: TestClient, categories: dict[str, UUID]
) -> Generator[_FakeActivity]:
    fake = _FakeActivity({categories["test-jazz"]: 7, categories["test-hiking"]: 2})
    application: Any = integration_client.app
    application.dependency_overrides[get_event_activity_reader] = lambda: fake
    try:
        yield fake
    finally:
        application.dependency_overrides.pop(get_event_activity_reader, None)


def _ours(client: TestClient, language: str = "en", **params: Any) -> list[str]:
    body = client.get(
        CATEGORIES, params={"limit": 100, **params}, headers={"Accept-Language": language}
    ).json()
    return [item["slug"] for item in body["items"] if item["slug"].startswith("test-")]


def test_a_guest_reads_the_active_categories_by_position(
    integration_client: TestClient, categories: dict[str, UUID]
) -> None:
    response = integration_client.get(
        CATEGORIES, params={"limit": 100}, headers={"Accept-Language": "en"}
    )

    assert response.status_code == 200
    body = response.json()
    ours = [item for item in body["items"] if item["slug"].startswith("test-")]
    assert [item["slug"] for item in ours] == ["test-chess", "test-hiking", "test-jazz"]
    assert ours[0] == {
        "id": str(categories["test-chess"]),
        "slug": "test-chess",
        "name": "Chess",
        "position": 900,
    }
    assert [item["position"] for item in body["items"]] == sorted(
        item["position"] for item in body["items"]
    )
    assert body["pagination"]["total_items"] == len(body["items"])


@pytest.mark.parametrize(
    ("language", "name"),
    [("ru", "Шахматы"), ("kk", "Шахмат"), ("en", "Chess"), ("de", "Шахматы"), (None, "Шахматы")],
)
def test_the_name_follows_accept_language(
    integration_client: TestClient, categories: dict[str, UUID], language: str | None, name: str
) -> None:
    headers = {} if language is None else {"Accept-Language": language}

    items = integration_client.get(CATEGORIES, params={"limit": 100}, headers=headers).json()[
        "items"
    ]

    assert {item["slug"]: item["name"] for item in items}["test-chess"] == name


def test_archived_categories_are_not_listed_or_counted(
    integration_client: TestClient, categories: dict[str, UUID]
) -> None:
    body = integration_client.get(CATEGORIES, params={"limit": 100}).json()

    assert "test-old" not in {item["slug"] for item in body["items"]}
    assert str(categories["test-old"]) not in {item["id"] for item in body["items"]}
    assert body["pagination"]["total_items"] == len(body["items"])


def test_only_the_contract_fields_are_served(
    integration_client: TestClient, categories: dict[str, UUID]
) -> None:
    item = integration_client.get(CATEGORIES).json()["items"][0]

    assert set(item) == {"id", "slug", "name", "position"}


def test_name_sorting_follows_the_language_and_reverses(
    integration_client: TestClient, categories: dict[str, UUID]
) -> None:
    en = _ours(integration_client, sort_key="name")
    en_desc = _ours(integration_client, sort_key="name", sorting_method="desc")
    ru = _ours(integration_client, "ru", sort_key="name")
    position_desc = _ours(integration_client, sorting_method="desc")

    assert en == ["test-chess", "test-hiking", "test-jazz"]  # Chess, Hiking, Jazz
    assert en_desc == en[::-1]
    assert ru == ["test-jazz", "test-hiking", "test-chess"]  # Джаз, Походы, Шахматы
    assert position_desc == ["test-jazz", "test-hiking", "test-chess"]


def test_popularity_descending_uses_the_event_counts_of_the_default_city(
    integration_client: TestClient, categories: dict[str, UUID], activity: _FakeActivity
) -> None:
    slugs = _ours(integration_client, sort_key="popularity", sorting_method="desc")

    assert slugs == ["test-jazz", "test-hiking", "test-chess"]
    assert activity.cities == [UUID(ALMATY_ID)]


def test_popularity_with_a_city_asks_the_port_for_that_city(
    integration_client: TestClient, categories: dict[str, UUID], activity: _FakeActivity
) -> None:
    other = uuid4()

    response = integration_client.get(
        CATEGORIES, params={"sort_key": "popularity", "city_id": str(other)}
    )

    assert response.status_code == 200
    assert activity.cities == [other]


def test_popularity_pages_after_sorting(
    integration_client: TestClient, categories: dict[str, UUID], activity: _FakeActivity
) -> None:
    everything = integration_client.get(
        CATEGORIES, params={"sort_key": "popularity", "sorting_method": "desc", "limit": 100}
    ).json()
    first = integration_client.get(
        CATEGORIES, params={"sort_key": "popularity", "sorting_method": "desc", "limit": 1}
    ).json()

    assert [item["slug"] for item in first["items"]] == ["test-jazz"]
    assert first["pagination"]["total_items"] == everything["pagination"]["total_items"]
    assert first["pagination"]["has_next"] is True


def test_the_interim_adapter_gives_the_position_order(
    integration_client: TestClient, categories: dict[str, UUID]
) -> None:
    for method in ("asc", "desc"):
        slugs = _ours(integration_client, sort_key="popularity", sorting_method=method)

        assert slugs == ["test-chess", "test-hiking", "test-jazz"]


def test_an_unknown_sort_key_is_invalid_sort_key(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(CATEGORIES, params={"sort_key": "created_at"}),
        status=422,
        error_code="INVALID_SORT_KEY",
    )


def test_a_malformed_city_id_is_a_validation_error(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(CATEGORIES, params={"city_id": "not-a-uuid"}),
        status=422,
        error_code="VALIDATION_FAILED",
    )


def test_a_bearer_token_is_accepted_but_never_required(integration_client: TestClient) -> None:
    assert integration_client.get(CATEGORIES).status_code == 200
    assert (
        integration_client.get(
            CATEGORIES, headers={"Authorization": "Bearer not-a-token"}
        ).status_code
        == 200
    )


def test_the_category_list_is_guest_rate_limited(integration_client: TestClient) -> None:
    headers = {"X-Client-Instance": INSTANCE}
    prefill_guest_limit()
    statuses = [integration_client.get(CATEGORIES, headers=headers).status_code]

    rejected = integration_client.get(CATEGORIES, headers=headers)

    assert statuses == [200]
    assert_error_response(rejected, status=429, error_code="RATE_LIMITED")


def test_the_openapi_document_declares_the_category_operation(
    integration_client: TestClient,
) -> None:
    operation = integration_client.get("/openapi.json").json()["paths"][CATEGORIES]["get"]

    assert operation["operationId"] == "catalogs_list_categories"
    assert operation["security"] == [{}, {"UserBearer": []}]
    parameters = {p["name"]: p for p in operation["parameters"]}
    assert parameters["sort_key"]["schema"]["default"] == "position"
    assert parameters["city_id"]["required"] is False
    assert parameters["city_id"]["in"] == "query"
    assert "uuid" in str(parameters["city_id"]["schema"])
