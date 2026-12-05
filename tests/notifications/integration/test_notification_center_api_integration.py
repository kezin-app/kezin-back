"""The notification center through the real app and the migrated tables (story 20-3; BRQ-10 S3,
A9, A13, R5, R6, R10, AC9, AC10, AC16, AC17; BRQ-12 S6, AC16). Rows are inserted through the
repository the creation pipeline uses."""

from collections.abc import Generator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.common.contracts.event_facts import EventRefValue, EventViewerSummary
from app.core.dependencies import get_event_reader
from app.modules.notifications.domain.entities import NewNotification, NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationModel,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_notification_repository import (
    SqlAlchemyNotificationRepository,
)
from app.modules.users.domain.enums import UserStatus
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation

pytestmark = pytest.mark.integration

CENTER = "/v1/notifications"
UNREAD = "/v1/notifications/unread-count"
READ_ALL = "/v1/notifications/read-all"
START_AT = "2026-12-05T13:00:00+00:00"


def _read(notification_id: UUID) -> str:
    return f"/v1/notifications/{notification_id}/read"


def _headers(access_token: str, language: str = "en") -> dict[str, str]:
    return {**auth_headers(access_token), "Accept-Language": language}


def _insert(user_id: UUID, **changes: Any) -> UUID:
    created_at = changes.pop("created_at", datetime.now(UTC) - timedelta(minutes=5))
    event_id = changes.pop("event_id", uuid4())
    values: dict[str, Any] = {
        "id": uuid4(),
        "user_id": user_id,
        "type": NotificationType.JOIN_REQUEST_DECIDED,
        "variant": NotificationVariant.APPROVED,
        "params": {"event_title": "Board games"},
        "event_id": event_id,
        "event_title": "Board games",
        "target": NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
        "source_outbox_id": uuid4(),
        "merge_key": None,
        "merge_window_ends_at": None,
        "counts_in_badge": True,
        "delivery_status": DeliveryStatus.DELIVERED,
        "held_until": None,
        "created_at": created_at,
        "expires_at": created_at + timedelta(days=30),
    }
    values.update(changes)
    notification = NewNotification(**values)

    async def insert(session: Any) -> None:
        assert await SqlAlchemyNotificationRepository(session).insert(notification)
        await session.commit()

    run_db_operation(insert)
    return notification.id


def _chat(user_id: UUID, **changes: Any) -> UUID:
    chat_id, event_id = uuid4(), uuid4()
    return _insert(
        user_id,
        type=NotificationType.CHAT_MESSAGE,
        variant=None,
        params={"event_title": "Board games", "preview": "See you at seven"},
        event_id=event_id,
        target=NotificationTarget(
            type=NotificationTargetType.CHAT, event_id=event_id, chat_id=chat_id
        ),
        counts_in_badge=False,
        **changes,
    )


def _read_at(notification_id: UUID) -> datetime | None:
    async def query(session: Any) -> datetime | None:
        return await session.scalar(
            select(NotificationModel.read_at).where(NotificationModel.id == notification_id)
        )

    return run_db_operation(query)


def _set(notification_id: UUID, **values: Any) -> None:
    async def command(session: Any) -> None:
        await session.execute(
            update(NotificationModel)
            .where(NotificationModel.id == notification_id)
            .values(**values)
        )
        await session.commit()

    run_db_operation(command)


class _EventSummaries:
    def __init__(self, places: Mapping[UUID, str | None]) -> None:
        self._places = places

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        now = datetime.now(UTC)
        return {
            event_id: EventViewerSummary(
                ref=EventRefValue(
                    event_id=event_id,
                    title="Board games",
                    type="private",
                    state="published",
                    start_at=now,
                    end_at=now + timedelta(hours=2),
                ),
                cover=None,
                place_text=self._places[event_id],
                cancellation_reason=None,
            )
            for event_id in event_ids
            if event_id in self._places
        }


@pytest.fixture
def client(integration_client: TestClient) -> Generator[TestClient]:
    yield integration_client
    integration_client.app.dependency_overrides.pop(get_event_reader, None)  # type: ignore[attr-defined]


def test_the_center_lists_live_items_of_the_caller_newest_first_rendered_per_language(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    other = create_authenticated_user(client, integration_settings)
    now = datetime.now(UTC)
    older = _insert(user.id, created_at=now - timedelta(days=3))
    chat = _chat(user.id, created_at=now - timedelta(minutes=1))
    expired = _insert(user.id, created_at=now - timedelta(days=31))
    dropped = _insert(user.id, delivery_status=DeliveryStatus.DROPPED)
    _insert(other.id)

    english = client.get(CENTER, headers=_headers(user.access_token, "en"))
    russian = client.get(CENTER, headers=_headers(user.access_token, "ru"))

    assert english.status_code == 200, english.text
    body = english.json()
    assert_matches_contract_schema(body, "NotificationItemPageResponse")
    ids = [item["notification_id"] for item in body["items"]]
    assert ids == [str(chat), str(older)]
    assert str(expired) not in ids and str(dropped) not in ids
    assert body["pagination"]["total_items"] == 2
    chat_item, decided = body["items"]
    assert chat_item["counts_in_badge"] is False
    assert chat_item["target"]["type"] == "chat"
    assert chat_item["target"]["chat_id"] is not None
    assert chat_item["target"]["request_id"] is None
    assert "See you at seven" in chat_item["message"]
    assert decided["event_title"] == "Board games"
    assert decided["is_read"] is False
    assert decided["title"] != russian.json()["items"][1]["title"]


def test_pages_and_the_ascending_order_follow_the_shared_list_query(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    now = datetime.now(UTC)
    ids = [_insert(user.id, created_at=now - timedelta(hours=hours)) for hours in (3, 2, 1)]

    first = client.get(
        CENTER, params={"limit": 2, "page_number": 1}, headers=_headers(user.access_token)
    ).json()
    oldest_first = client.get(
        CENTER, params={"sorting_method": "asc"}, headers=_headers(user.access_token)
    ).json()

    assert [item["notification_id"] for item in first["items"]] == [str(ids[2]), str(ids[1])]
    assert first["pagination"]["has_next"] is True
    assert first["pagination"]["total_pages"] == 2
    assert [item["notification_id"] for item in oldest_first["items"]] == [str(i) for i in ids]


def test_an_unknown_sort_key_is_refused(client: TestClient, integration_settings: Any) -> None:
    user = create_authenticated_user(client, integration_settings)

    response = client.get(CENTER, params={"sort_key": "type"}, headers=_headers(user.access_token))

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_a_private_reminder_shows_its_address_to_a_member_only(
    client: TestClient, integration_settings: Any
) -> None:
    member = create_authenticated_user(client, integration_settings)
    outsider = create_authenticated_user(client, integration_settings)
    event_id = uuid4()
    reminder = {
        "type": NotificationType.REMINDER_2H,
        "variant": None,
        "params": {"event_title": "Board games", "start_at": START_AT},
        "event_id": event_id,
    }
    _insert(member.id, **reminder)
    _insert(outsider.id, **reminder)

    client.app.dependency_overrides[get_event_reader] = lambda: _EventSummaries(  # type: ignore[attr-defined]
        {event_id: "Abay Ave 10"}
    )
    shown = client.get(CENTER, headers=_headers(member.access_token)).json()
    client.app.dependency_overrides[get_event_reader] = lambda: _EventSummaries(  # type: ignore[attr-defined]
        {event_id: None}
    )
    hidden = client.get(CENTER, headers=_headers(outsider.access_token)).json()

    assert "Abay Ave 10" in shown["items"][0]["message"]
    assert "Abay Ave 10" not in hidden["items"][0]["message"]
    assert hidden["items"][0]["message"].endswith("See the event for details")


def test_the_badge_counts_unread_live_items_without_chat_messages(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    _insert(user.id)
    _insert(user.id)
    read = _insert(user.id)
    _set(read, read_at=datetime.now(UTC))
    _chat(user.id)
    _insert(user.id, created_at=datetime.now(UTC) - timedelta(days=31))
    _insert(create_authenticated_user(client, integration_settings).id)

    response = client.get(UNREAD, headers=_headers(user.access_token))

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "NotificationUnreadCountResponse")
    assert response.json() == {"unread_count": 2}


def test_marking_an_item_read_is_idempotent_and_returns_the_new_badge(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    item = _insert(user.id)
    _insert(user.id)

    first = client.post(_read(item), headers=_headers(user.access_token))
    first_read_at = _read_at(item)
    again = client.post(_read(item), headers=_headers(user.access_token))

    assert first.status_code == 200, first.text
    assert_matches_contract_schema(first.json(), "NotificationUnreadCountResponse")
    assert first.json() == {"unread_count": 1}
    assert again.json() == {"unread_count": 1}
    assert first_read_at is not None
    assert _read_at(item) == first_read_at
    listed = client.get(CENTER, headers=_headers(user.access_token)).json()["items"]
    assert {entry["notification_id"]: entry["is_read"] for entry in listed}[str(item)] is True


def test_a_chat_item_can_be_marked_read_without_changing_the_badge(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    chat = _chat(user.id)
    _insert(user.id)

    response = client.post(_read(chat), headers=_headers(user.access_token))

    assert response.json() == {"unread_count": 1}
    assert _read_at(chat) is not None


@pytest.mark.parametrize("kind", ["foreign", "expired", "dropped", "unknown"])
def test_an_id_that_is_not_a_live_item_of_the_caller_is_not_found(
    client: TestClient, integration_settings: Any, kind: str
) -> None:
    user = create_authenticated_user(client, integration_settings)
    now = datetime.now(UTC)
    notification_id = {
        "foreign": lambda: _insert(create_authenticated_user(client, integration_settings).id),
        "expired": lambda: _insert(user.id, created_at=now - timedelta(days=31)),
        "dropped": lambda: _insert(user.id, delivery_status=DeliveryStatus.DROPPED),
        "unknown": uuid4,
    }[kind]()

    response = client.post(_read(notification_id), headers=_headers(user.access_token))

    assert_error_response(response, status=404, error_code="NOTIFICATION_NOT_FOUND")
    assert response.json()["details"]["type"] == "silent"
    if kind != "unknown":
        assert _read_at(notification_id) is None


def test_a_malformed_id_is_a_validation_error(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)

    response = client.post("/v1/notifications/not-a-uuid/read", headers=_headers(user.access_token))

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_mark_all_read_includes_chat_items_and_clears_the_badge(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)
    other = create_authenticated_user(client, integration_settings)
    items = [_insert(user.id), _insert(user.id), _chat(user.id)]
    others = _insert(other.id)

    response = client.post(READ_ALL, headers=_headers(user.access_token))

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "NotificationUnreadCountResponse")
    assert response.json() == {"unread_count": 0}
    assert all(_read_at(item) is not None for item in items)
    assert _read_at(others) is None
    assert client.get(UNREAD, headers=_headers(user.access_token)).json() == {"unread_count": 0}


def test_guests_have_no_access(client: TestClient) -> None:
    assert client.get(CENTER).status_code == 401
    assert client.get(UNREAD).status_code == 401
    assert client.post(_read(uuid4())).status_code == 401
    assert client.post(READ_ALL).status_code == 401


def test_a_restricted_session_is_refused(client: TestClient, integration_settings: Any) -> None:
    suspended = create_authenticated_user(client, integration_settings, status=UserStatus.SUSPENDED)
    headers = _headers(suspended.access_token)

    for response in (
        client.get(CENTER, headers=headers),
        client.get(UNREAD, headers=headers),
        client.post(_read(uuid4()), headers=headers),
        client.post(READ_ALL, headers=headers),
    ):
        assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")
