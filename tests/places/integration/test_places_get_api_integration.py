"""`GET /v1/places/{place_id}` through the real app and the migrated tables (story 11-4):
details of active and archived places, guest and signed-in variants, hours and availability,
the unknown id and the guest rate limit."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.error_contract import assert_error_response
from tests.factories.places import localized, make_exception, make_photo, seed_place
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    prefill_guest_limit,
    run_db_operation,
)

pytestmark = pytest.mark.integration

INSTANCE = "synthetic-instance-0012"


def _seed(**kwargs: Any) -> UUID:
    async def operation(session: Any) -> UUID:
        place = await seed_place(session, **kwargs)
        place_id: UUID = place.id
        await session.commit()
        return place_id

    return run_db_operation(operation)


def _url(place_id: UUID | str) -> str:
    return f"/v1/places/{place_id}"


def test_a_guest_reads_a_venue_with_weekly_hours_exceptions_and_no_tips(
    integration_client: TestClient,
) -> None:
    category = uuid4()
    place_id = _seed(
        description=localized("Большое описание"),
        how_to_get=localized("Автобус 12"),
        tips=localized("Приходите заранее"),
        categories=[category],
        photos=[make_photo(uuid4(), 0), make_photo(uuid4(), 1)],
        exceptions=[
            make_exception(uuid4(), date(2026, 12, 31), note=localized("Новый год")),
            make_exception(
                uuid4(),
                date(2026, 12, 25),
                is_closed=False,
                intervals=[{"opens": "12:00", "closes": "24:00"}],
            ),
        ],
    )

    response = integration_client.get(_url(place_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["place_id"] == str(place_id)
    assert body["state"] == "active"
    assert body["description"] == "Большое описание"
    assert (body["how_to_get"], body["tips"]) == (None, None)
    assert body["weekly_hours"]["monday"] == [{"opens": "10:00", "closes": "22:00"}]
    assert [item["date"] for item in body["hours_exceptions"]] == ["2026-12-25", "2026-12-31"]
    assert body["hours_exceptions"][0]["intervals"] == [{"opens": "12:00", "closes": "24:00"}]
    assert body["hours_exceptions"][1] == {
        "date": "2026-12-31",
        "is_closed": True,
        "intervals": [],
        "note": "Новый год",
    }
    assert body["access"] is None
    assert body["photos"] == []  # no media resolves until the media epic binds images
    assert body["categories"] == []  # the category catalog is empty
    assert body["upcoming_events_count"] == 0
    assert body["city"]["name"] == "Алматы"


def test_a_signed_in_user_also_gets_directions_and_tips(
    integration_client: TestClient, integration_settings: Settings
) -> None:
    place_id = _seed(how_to_get=localized("Автобус 12"), tips=localized("Приходите заранее"))
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.get(_url(place_id), headers=auth_headers(user.access_token))

    assert response.status_code == 200
    assert response.json()["how_to_get"] == "Автобус 12"
    assert response.json()["tips"] == "Приходите заранее"


def test_an_invalid_token_is_unauthorized(integration_client: TestClient) -> None:
    place_id = _seed()

    response = integration_client.get(
        _url(place_id), headers={"Authorization": "Bearer not-a-token"}
    )

    assert response.status_code == 401


def test_a_nature_place_returns_access_rules_and_no_weekly_hours(
    integration_client: TestClient,
) -> None:
    place_id = _seed(kind="nature", access_pass_required=True)

    body = integration_client.get(_url(place_id)).json()

    assert body["weekly_hours"] is None
    assert body["hours_exceptions"] == []
    assert body["access"]["pass_required"] is True
    assert body["access"]["season_start"] == "05-01"


def test_an_archived_place_stays_readable_by_id(integration_client: TestClient) -> None:
    place_id = _seed(state="archived")

    response = integration_client.get(_url(place_id))

    assert response.status_code == 200
    assert response.json()["state"] == "archived"


def test_an_unknown_place_is_not_found(integration_client: TestClient) -> None:
    response = integration_client.get(_url(uuid4()))

    assert_error_response(response, status=404, error_code="PLACE_NOT_FOUND")


def test_hours_on_date_and_availability_follow_the_query(integration_client: TestClient) -> None:
    place_id = _seed()

    response = integration_client.get(
        _url(place_id),
        params={
            "on_date": "2026-12-07",
            "start_at": "2026-12-07T16:30:00Z",
            "end_at": "2026-12-07T17:30:00Z",
        },
    )

    body = response.json()
    assert body["hours_on_date"]["intervals"] == [{"opens": "10:00", "closes": "22:00"}]
    # 21:30 to 22:30 local time runs past closing time.
    assert body["availability"] == "closed"


def test_an_incomplete_interval_is_a_validation_error(integration_client: TestClient) -> None:
    place_id = _seed()

    response = integration_client.get(_url(place_id), params={"end_at": "2026-12-07T17:30:00Z"})

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_a_malformed_place_id_is_a_validation_error(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(_url("not-a-uuid")), status=422, error_code="VALIDATION_FAILED"
    )


def test_the_sixty_first_guest_request_is_rate_limited(integration_client: TestClient) -> None:
    place_id = _seed()
    prefill_guest_limit()
    statuses = [
        integration_client.get(_url(place_id), headers={"X-Client-Instance": INSTANCE}).status_code
    ]

    rejected = integration_client.get(_url(place_id), headers={"X-Client-Instance": INSTANCE})

    assert statuses == [200]
    assert_error_response(rejected, status=429, error_code="RATE_LIMITED")


def test_the_openapi_document_declares_anonymous_and_bearer_access(
    integration_client: TestClient,
) -> None:
    operation = integration_client.get("/openapi.json").json()["paths"]["/v1/places/{place_id}"][
        "get"
    ]

    assert operation["security"] == [{}, {"UserBearer": []}]
    assert operation["operationId"] == "places_get_place"
