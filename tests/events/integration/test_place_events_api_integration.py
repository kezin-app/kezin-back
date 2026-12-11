"""`GET /v1/feed/places/{place_id}` (BRQ-04 R24) through the real app and PostgreSQL; only the
ports whose owner is not built are fakes (`tests.events.read_side_support`)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.common.contracts.event_membership import ViewerRelation
from app.modules.events.domain.enums import EventState, EventType
from tests.contract_bodies import assert_matches_contract_schema
from tests.events.read_side_support import ALMATY_ID, INSTANCE, Fakes, seed
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
)

pytestmark = pytest.mark.integration

PATH = "/v1/feed/places/{}"


@pytest.fixture()
def user(integration_client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(integration_client, integration_settings)


def _event(category: UUID, place: UUID, *, in_hours: float = 360, **options: Any) -> Any:
    options.setdefault("city_id", ALMATY_ID)
    options.setdefault("organizer_id", uuid4())
    return seed(
        category_id=category,
        location_place_id=place,
        start_at=datetime.now(UTC) + timedelta(hours=in_hours),
        **options,
    )


def _get(client: TestClient, user: AuthenticatedUser, place: UUID | str, **params: Any) -> Any:
    headers = {"X-Client-Instance": INSTANCE, **auth_headers(user.access_token)}
    return client.get(PATH.format(place), headers=headers, params=params)


def _ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["event_id"] for item in response.json()["items"]]


def test_only_upcoming_published_public_events_of_the_place_are_listed_by_start(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    place = uuid4()
    later = _event(category_id, place, in_hours=400)
    sooner = _event(category_id, place, in_hours=380)
    _event(category_id, uuid4())
    _event(category_id, place, in_hours=-0.2)
    attended = _event(category_id, place, audience=EventType.PRIVATE)
    fakes.membership.relate(user.id, attended.id, ViewerRelation.GOING)
    for state in (
        EventState.DRAFT,
        EventState.UNDER_REVIEW,
        EventState.HIDDEN,
        EventState.CANCELLED,
    ):
        _event(category_id, place, state=state)

    response = _get(integration_client, user, place)

    assert _ids(response) == [str(sooner.id), str(later.id)]
    assert response.json()["pagination"]["total_items"] == 2
    assert response.headers["Cache-Control"] == "private, no-store"
    assert_matches_contract_schema(response.json(), "EventViewerCardPageResponse")


def test_events_of_an_organizer_who_blocked_the_viewer_are_left_out_one_way_only(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    place, blocker, blocked = uuid4(), uuid4(), uuid4()
    fakes.blocks.pairs |= {(blocker, user.id), (user.id, blocked)}
    _event(category_id, place, organizer_id=blocker)
    by_blocked = _event(category_id, place, organizer_id=blocked)

    response = _get(integration_client, user, place)

    assert _ids(response) == [str(by_blocked.id)]
    assert response.json()["pagination"]["total_items"] == 1


def test_the_list_pages_in_start_order_whatever_the_sort_parameters(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    place = uuid4()
    events = [_event(category_id, place, in_hours=360 + hour) for hour in range(3)]

    first = _get(integration_client, user, place, limit=2, sorting_method="desc")
    second = _get(integration_client, user, place, limit=2, page_number=2, sort_key="title")

    assert _ids(first) + _ids(second) == [str(event.id) for event in events]
    assert first.json()["pagination"]["has_next"] is True
    assert second.json()["pagination"] == {
        "page": 2,
        "limit": 2,
        "total_items": 3,
        "total_pages": 2,
        "has_next": False,
        "has_previous": True,
    }


def test_a_place_without_events_answers_an_empty_page(
    integration_client: TestClient, user: AuthenticatedUser, fakes: Fakes
) -> None:
    response = _get(integration_client, user, uuid4())

    assert _ids(response) == []
    assert response.json()["pagination"]["total_items"] == 0


def test_a_guest_and_a_malformed_place_id_are_refused(
    integration_client: TestClient, user: AuthenticatedUser, fakes: Fakes
) -> None:
    assert integration_client.get(PATH.format(uuid4())).status_code == 401
    assert _get(integration_client, user, "not-a-uuid").status_code == 422
