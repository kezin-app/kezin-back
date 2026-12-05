"""`PUT/DELETE /v1/events/{event_id}/saved` and `GET /v1/feed/saved` through the real app and
PostgreSQL; only the ports whose owner is not built are fakes (`tests.events.read_side_support`)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.common.contracts.event_membership import ViewerRelation
from app.modules.events.domain.enums import EventState, EventType
from tests.error_contract import assert_error_response
from tests.events.read_side_support import ALMATY_ID, INSTANCE, Fakes, execute_sql, seed
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

SAVE = "/v1/events/{}/saved"
SAVED = "/v1/feed/saved"


@pytest.fixture()
def user(integration_client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(integration_client, integration_settings)


def _event(category: UUID, **options: Any) -> Any:
    options.setdefault("start_at", datetime.now(UTC) + timedelta(days=15))
    options.setdefault("city_id", ALMATY_ID)
    options.setdefault("organizer_id", uuid4())
    return seed(category_id=category, **options)


def _call(
    client: TestClient, method: str, path: str, user: AuthenticatedUser, **params: Any
) -> Any:
    headers = {"X-Client-Instance": INSTANCE, **auth_headers(user.access_token)}
    return client.request(method, path, headers=headers, params=params)


def _save(client: TestClient, user: AuthenticatedUser, event: Any) -> Any:
    return _call(client, "PUT", SAVE.format(event.id), user)


def _saved_ids(client: TestClient, user: AuthenticatedUser, **params: Any) -> list[str]:
    response = _call(client, "GET", SAVED, user, **params)
    assert response.status_code == 200, response.text
    return [item["event_id"] for item in response.json()["items"]]


def _stamp_saves(user: AuthenticatedUser, saved_at: dict[UUID, datetime]) -> None:
    async def operation(session: Any) -> None:
        for event_id, moment in saved_at.items():
            await session.execute(
                text(
                    "UPDATE event_saves SET created_at = :at "
                    "WHERE user_id = :user AND event_id = :event"
                ),
                {"at": moment, "user": user.id, "event": event_id},
            )
        await session.commit()

    run_db_operation(operation)


def test_saving_and_unsaving_are_idempotent_and_the_card_shows_the_saved_state(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    event = _event(category_id)

    first = _save(integration_client, user, event)
    second = _save(integration_client, user, event)

    assert first.json() == second.json() == {"event_id": str(event.id), "is_saved": True}
    listed = _call(integration_client, "GET", SAVED, user).json()["items"]
    assert [item["event_id"] for item in listed] == [str(event.id)]
    assert listed[0]["viewer"]["is_saved"] is True

    removed = _call(integration_client, "DELETE", SAVE.format(event.id), user)
    again = _call(integration_client, "DELETE", SAVE.format(event.id), user)

    assert removed.json() == again.json() == {"event_id": str(event.id), "is_saved": False}
    assert _saved_ids(integration_client, user) == []


def test_an_event_the_user_cannot_open_cannot_be_saved_and_the_answer_never_says_why(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    private = _event(category_id, audience=EventType.PRIVATE)
    frozen = _event(category_id, state=EventState.HIDDEN)
    blocked = uuid4()
    fakes.blocks.pairs.add((blocked, user.id))
    by_blocker = _event(category_id, organizer_id=blocked)

    for event in (private, frozen, by_blocker, type("Gone", (), {"id": uuid4()})):
        assert_error_response(
            _save(integration_client, user, event), status=404, error_code="EVENT_NOT_FOUND"
        )
    assert _saved_ids(integration_client, user) == []


def test_a_member_can_save_a_private_event_and_an_organizer_can_save_their_own(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    attended = _event(category_id, audience=EventType.PRIVATE)
    fakes.membership.relate(user.id, attended.id, ViewerRelation.GOING)
    own = _event(category_id, audience=EventType.PRIVATE, organizer_id=user.id)

    assert _save(integration_client, user, attended).status_code == 200
    assert _save(integration_client, user, own).status_code == 200
    assert set(_saved_ids(integration_client, user)) == {str(attended.id), str(own.id)}


def test_the_list_hides_what_the_user_can_no_longer_see_but_keeps_cancelled_events(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    public = _event(category_id)
    cancelled = _event(category_id, state=EventState.CANCELLED)
    private_member = _event(category_id, audience=EventType.PRIVATE)
    private_left = _event(category_id, audience=EventType.PRIVATE)
    unpublished = _event(category_id)
    hidden_later = _event(category_id)
    blocked_later = _event(category_id, organizer_id=uuid4())
    for event in (
        public,
        cancelled,
        private_member,
        private_left,
        unpublished,
        hidden_later,
        blocked_later,
    ):
        execute_sql(
            "INSERT INTO event_saves (user_id, event_id, created_at) VALUES (:u, :e, now())",
            u=user.id,
            e=event.id,
        )
    fakes.membership.relate(user.id, private_member.id, ViewerRelation.GOING)
    execute_sql("UPDATE events SET state = 'hidden' WHERE id = :id", id=hidden_later.id)
    execute_sql(
        "UPDATE events SET state = 'draft', review_reasons = NULL WHERE id = :id",
        id=unpublished.id,
    )
    fakes.blocks.pairs.add((blocked_later.organizer_id, user.id))

    response = _call(integration_client, "GET", SAVED, user)

    ids = {item["event_id"] for item in response.json()["items"]}
    assert ids == {str(public.id), str(cancelled.id), str(private_member.id)}
    assert response.json()["pagination"]["total_items"] == 3
    assert response.headers["Cache-Control"] == "private, no-store"
    states = {item["event_id"]: item["state"] for item in response.json()["items"]}
    assert states[str(cancelled.id)] == "cancelled"


def test_the_list_sorts_by_start_or_by_save_time_in_either_direction_and_pages(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    base = datetime.now(UTC) + timedelta(days=15)
    first = _event(category_id, start_at=base)
    second = _event(category_id, start_at=base + timedelta(hours=1))
    third = _event(category_id, start_at=base + timedelta(hours=2))
    for event in (third, first, second):
        assert _save(integration_client, user, event).status_code == 200
    now = datetime.now(UTC)
    _stamp_saves(
        user,
        {third.id: now - timedelta(hours=3), first.id: now - timedelta(hours=2), second.id: now},
    )

    by_start = _saved_ids(integration_client, user, sorting_method="asc")
    by_start_desc = _saved_ids(integration_client, user, sort_key="start_at")
    newest_saved = _saved_ids(integration_client, user, sort_key="created_at")
    oldest_saved = _saved_ids(integration_client, user, sort_key="created_at", sorting_method="asc")
    page_two = _saved_ids(integration_client, user, limit=2, page_number=2, sorting_method="asc")

    ids = [str(event.id) for event in (first, second, third)]
    assert by_start == ids
    assert by_start_desc == ids[::-1]
    assert newest_saved == [str(second.id), str(first.id), str(third.id)]
    assert oldest_saved == [str(third.id), str(first.id), str(second.id)]
    assert page_two == [str(third.id)]


def test_an_unknown_sort_key_is_refused_and_every_call_needs_a_signed_in_user(
    integration_client: TestClient, user: AuthenticatedUser, category_id: UUID, fakes: Fakes
) -> None:
    assert_error_response(
        _call(integration_client, "GET", SAVED, user, sort_key="title"),
        status=422,
        error_code="INVALID_SORT_KEY",
    )

    event = _event(category_id)
    for method, path in (
        ("PUT", SAVE.format(event.id)),
        ("DELETE", SAVE.format(event.id)),
        ("GET", SAVED),
    ):
        response = integration_client.request(method, path)
        assert response.status_code == 401
