"""`GET /v1/places` through the real app, the migrated tables and Redis (story 11-3): guest
access, filters, the three sort keys, availability, the near point that is never logged and the
guest rate limit."""

import logging
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import WKTElement

from app.core.dependencies import get_event_activity_reader
from tests.error_contract import assert_error_response
from tests.factories.places import localized, make_exception, make_photo, seed_place
from tests.integration_helpers import prefill_guest_limit, run_db_operation

pytestmark = pytest.mark.integration

PLACES = "/v1/places"
INSTANCE = "synthetic-instance-0011"
MONDAY = "2026-12-07"
NEAR_PARK = "POINT(76.95 43.25)"
FAR_PARK = "POINT(77.10 43.40)"


def _seed(**kwargs: Any) -> UUID:
    async def operation(session: Any) -> UUID:
        place = await seed_place(session, **kwargs)
        place_id: UUID = place.id
        await session.commit()
        return place_id

    return run_db_operation(operation)


def _names(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["name"] for item in response.json()["items"]]


class _Activity:
    def __init__(self, counts: Mapping[UUID, int]) -> None:
        self.counts = counts

    async def count_upcoming_public_events_by_place(
        self, place_ids: Sequence[UUID]
    ) -> Mapping[UUID, int]:
        return {pid: self.counts.get(pid, 0) for pid in place_ids}

    async def count_upcoming_public_events_by_category(self, city_id: UUID) -> Mapping[UUID, int]:
        return {}


def test_a_guest_lists_active_places_by_name_without_archived_ones(
    integration_client: TestClient,
) -> None:
    _seed(name_ru="Бета", name_en="Beta")
    _seed(name_ru="Альфа", name_en="Alpha")
    _seed(name_ru="Старое", state="archived")

    response = integration_client.get(PLACES, params={"sort_key": "name"})

    assert _names(response) == ["Альфа", "Бета"]
    body = response.json()
    assert body["pagination"]["total_items"] == 2
    card = body["items"][0]
    assert card["city"]["name"] == "Алматы"
    assert card["kind_label"] == "Заведение · кафе"
    assert card["address"]["text"] == "Almaty, Abay 1"
    assert card["address"]["point"] == {
        "lat": pytest.approx(43.2567),
        "lng": pytest.approx(76.9286),
    }
    assert card["upcoming_events_count"] == 0
    assert (card["hours_on_date"], card["availability"], card["access"]) == (None, None, None)
    assert card["cover"] is None
    assert card["checked_at"] == "2026-11-20"


def test_names_follow_accept_language_with_a_ru_fallback(integration_client: TestClient) -> None:
    _seed(name_ru="Кофе", name_kk="", name_en="Coffee")

    english = integration_client.get(PLACES, headers={"Accept-Language": "en"})
    kazakh = integration_client.get(PLACES, headers={"Accept-Language": "kk"})

    assert _names(english) == ["Coffee"]
    assert _names(kazakh) == ["Кофе"]
    assert english.json()["items"][0]["kind_label"] == "Venue · cafe"


def test_a_bearer_token_is_accepted_but_never_required(integration_client: TestClient) -> None:
    assert integration_client.get(PLACES).status_code == 200
    assert (
        integration_client.get(PLACES, headers={"Authorization": "Bearer not-a-token"}).status_code
        == 200
    )


def test_kind_category_and_name_filters(integration_client: TestClient) -> None:
    category = uuid4()
    _seed(name_ru="Кофейня", categories=[category])
    _seed(name_ru="Озеро", kind="nature", name_en="Lake")
    _seed(name_ru="Кино")

    assert _names(
        integration_client.get(PLACES, params={"kind": "nature", "sort_key": "name"})
    ) == ["Озеро"]
    assert _names(integration_client.get(PLACES, params={"category_id": str(category)})) == [
        "Кофейня"
    ]
    assert _names(integration_client.get(PLACES, params={"q": "ОЗЕР"})) == ["Озеро"]
    assert _names(integration_client.get(PLACES, params={"q": "lake"})) == ["Озеро"]
    assert _names(integration_client.get(PLACES, params={"q": "100%"})) == []


def test_a_search_text_shorter_than_two_characters_is_refused(
    integration_client: TestClient,
) -> None:
    response = integration_client.get(PLACES, params={"q": "а"})

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_popularity_orders_by_upcoming_events_then_name(integration_client: TestClient) -> None:
    quiet = _seed(name_ru="Аааа")
    busy = _seed(name_ru="Яяяя")
    middle = _seed(name_ru="Бббб")
    application = integration_client.app
    application.dependency_overrides[get_event_activity_reader] = lambda: _Activity(  # type: ignore[attr-defined]
        {busy: 5, middle: 2, quiet: 0}
    )
    try:
        response = integration_client.get(PLACES)
    finally:
        application.dependency_overrides.pop(get_event_activity_reader, None)  # type: ignore[attr-defined]

    assert _names(response) == ["Яяяя", "Бббб", "Аааа"]
    assert [item["upcoming_events_count"] for item in response.json()["items"]] == [5, 2, 0]


def test_distance_orders_from_the_near_point_or_the_city_centre(
    integration_client: TestClient,
) -> None:
    _seed(name_ru="Далеко", point=WKTElement(FAR_PARK, srid=4326))
    _seed(name_ru="Рядом", point=WKTElement(NEAR_PARK, srid=4326))

    near = integration_client.get(
        PLACES, params={"sort_key": "distance", "near_lat": 43.4, "near_lng": 77.1}
    )
    default = integration_client.get(PLACES, params={"sort_key": "distance"})
    reversed_order = integration_client.get(
        PLACES, params={"sort_key": "distance", "sorting_method": "desc"}
    )

    assert _names(near) == ["Далеко", "Рядом"]
    assert _names(default) == ["Рядом", "Далеко"]
    assert _names(reversed_order) == ["Далеко", "Рядом"]


def test_one_near_coordinate_alone_is_a_validation_error(integration_client: TestClient) -> None:
    response = integration_client.get(PLACES, params={"sort_key": "distance", "near_lat": 43.2})

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_the_near_point_never_reaches_the_logs(
    integration_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _seed(name_ru="Место")
    caplog.set_level(logging.DEBUG)

    response = integration_client.get(
        PLACES, params={"sort_key": "distance", "near_lat": 43.2567, "near_lng": 76.9286}
    )

    assert response.status_code == 200
    # The test client's own `httpx` request line is not the server's log.
    logged = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith("httpx")
    )
    assert "near_lat" not in logged
    assert "43.2567" not in logged and "76.9286" not in logged
    assert "43.26" not in logged and "76.93" not in logged


def test_hours_on_date_and_availability_for_a_venue(integration_client: TestClient) -> None:
    _seed(exceptions=[make_exception(uuid4(), date(2026, 12, 8), note=localized("Праздник"))])

    monday = integration_client.get(
        PLACES,
        params={
            "on_date": MONDAY,
            "start_at": "2026-12-07T07:00:00Z",
            "end_at": "2026-12-07T09:00:00Z",
        },
    )
    tuesday = integration_client.get(
        PLACES,
        params={
            "on_date": "2026-12-08",
            "start_at": "2026-12-08T07:00:00Z",
            "end_at": "2026-12-08T09:00:00Z",
        },
    )

    first = monday.json()["items"][0]
    assert first["hours_on_date"] == {
        "date": MONDAY,
        "is_closed": False,
        "intervals": [{"opens": "10:00", "closes": "22:00"}],
        "is_exception": False,
        "note": None,
    }
    assert first["availability"] == "open"
    second = tuesday.json()["items"][0]
    assert second["hours_on_date"]["is_closed"] is True
    assert second["hours_on_date"]["note"] == "Праздник"
    assert second["availability"] == "closed"


def test_a_nature_place_shows_access_rules_and_closed_for_season(
    integration_client: TestClient,
) -> None:
    _seed(kind="nature", access_pass_required=True)

    response = integration_client.get(
        PLACES,
        params={
            "on_date": MONDAY,
            "start_at": "2026-12-07T07:00:00Z",
            "end_at": "2026-12-07T09:00:00Z",
        },
    )

    card = response.json()["items"][0]
    assert card["access"] == {
        "season_text": "May to October",
        "season_start": "05-01",
        "season_end": "10-31",
        "entry_text": "Free entry",
        "pass_required": True,
    }
    assert card["hours_on_date"] is None
    assert card["availability"] == "closed_for_season"


def test_the_cover_appears_only_when_media_resolves_it(integration_client: TestClient) -> None:
    _seed(photos=[make_photo(uuid4(), 0)])

    response = integration_client.get(PLACES)

    assert response.json()["items"][0]["cover"] is None


def test_an_unknown_city_an_unknown_sort_key_and_a_bad_interval_are_refused(
    integration_client: TestClient,
) -> None:
    unknown_city = integration_client.get(PLACES, params={"city_id": str(uuid4())})
    bad_sort = integration_client.get(PLACES, params={"sort_key": "rating"})
    one_bound = integration_client.get(PLACES, params={"start_at": "2026-12-07T07:00:00Z"})
    reversed_interval = integration_client.get(
        PLACES, params={"start_at": "2026-12-07T09:00:00Z", "end_at": "2026-12-07T07:00:00Z"}
    )

    assert_error_response(unknown_city, status=422, error_code="CITY_INVALID")
    assert_error_response(bad_sort, status=422, error_code="INVALID_SORT_KEY")
    assert_error_response(one_bound, status=422, error_code="VALIDATION_FAILED")
    assert_error_response(reversed_interval, status=422, error_code="VALIDATION_FAILED")


def test_places_are_paginated(integration_client: TestClient) -> None:
    for name in ("А", "Б", "В"):
        _seed(name_ru=f"{name}место")

    page = integration_client.get(PLACES, params={"sort_key": "name", "limit": 2, "page_number": 2})

    assert _names(page) == ["Вместо"]
    assert page.json()["pagination"]["total_pages"] == 2


def test_the_sixty_first_guest_request_is_rate_limited(integration_client: TestClient) -> None:
    prefill_guest_limit()
    statuses = [integration_client.get(PLACES, headers={"X-Client-Instance": INSTANCE}).status_code]

    rejected = integration_client.get(PLACES, headers={"X-Client-Instance": INSTANCE})

    assert statuses == [200]
    body = assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    assert "retry_at" in body["details"]


def test_the_openapi_document_declares_anonymous_and_bearer_access(
    integration_client: TestClient,
) -> None:
    operation = integration_client.get("/openapi.json").json()["paths"][PLACES]["get"]

    assert operation["security"] == [{}, {"UserBearer": []}]
    assert operation["operationId"] == "places_list_places"
