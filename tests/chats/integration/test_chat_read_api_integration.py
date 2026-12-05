"""`GET /v1/chats/events/{event_id}/chat` and `GET /v1/chats/{chat_id}` through the real app,
the real events, participations and blocks readers and the migrated tables (story 19-3; BRQ-09
S1, A1, A2, A10, R1, R8, AC2, AC4, AC11), and the repository methods they rely on."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
    ChatReadMarkerModel,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.factories.events import seed_event
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

BASE = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _seed_chat(organizer_id: UUID, **chat_values: Any) -> tuple[UUID, UUID]:
    """A published event of `organizer_id` and its chat; returns (event_id, chat_id)."""

    async def operation(session: Any) -> tuple[UUID, UUID]:
        event = await seed_event(session, organizer_id=organizer_id, title="Board games night")
        chat = ChatModel(
            event_id=event.id,
            organizer_id=organizer_id,
            event_end_at=event.end_at,
            read_only_at=event.end_at + timedelta(days=7),
            **chat_values,
        )
        session.add(chat)
        await session.commit()
        return event.id, chat.id

    return run_db_operation(operation)


def _seed_participation(event_id: UUID, user_id: UUID, status: str) -> None:
    async def operation(session: Any) -> None:
        session.add(
            ParticipationModel(
                event_id=event_id,
                user_id=user_id,
                status=status,
                join_path="open" if status != "pending" else "approval",
                requested_at=BASE if status == "pending" else None,
                joined_at=BASE if status in ("going", "left") else None,
                left_at=BASE + timedelta(hours=1) if status == "left" else None,
                end_reason="self" if status == "left" else None,
                created_at=BASE,
            )
        )
        await session.commit()

    run_db_operation(operation)


def _seed_messages(chat_id: UUID, *rows: dict[str, Any]) -> list[UUID]:
    async def operation(session: Any) -> list[UUID]:
        models = [ChatMessageModel(chat_id=chat_id, **row) for row in rows]
        session.add_all(models)
        await session.commit()
        return [model.id for model in models]

    return run_db_operation(operation)


def _user_message(author: UUID, minutes: int, **values: Any) -> dict[str, Any]:
    return {
        "kind": "user",
        "author_id": author,
        "text": "hello",
        "created_at": BASE + timedelta(minutes=minutes),
        **values,
    }


def _seed_marker(chat_id: UUID, user_id: UUID, message_id: UUID, minutes: int) -> None:
    async def operation(session: Any) -> None:
        session.add(
            ChatReadMarkerModel(
                chat_id=chat_id,
                user_id=user_id,
                last_read_message_id=message_id,
                last_read_created_at=BASE + timedelta(minutes=minutes),
            )
        )
        await session.commit()

    run_db_operation(operation)


def _seed_block(blocker: UUID, blocked: UUID) -> None:
    async def operation(session: Any) -> None:
        session.add(BlockModel(blocker_id=blocker, blocked_id=blocked, created_at=BASE))
        await session.commit()

    run_db_operation(operation)


def _by_event(client: TestClient, user: AuthenticatedUser, event_id: UUID | str) -> Any:
    return client.get(f"/v1/chats/events/{event_id}/chat", headers=auth_headers(user.access_token))


def _by_id(client: TestClient, user: AuthenticatedUser, chat_id: UUID | str) -> Any:
    return client.get(f"/v1/chats/{chat_id}", headers=auth_headers(user.access_token))


def _users(client: TestClient, settings: Any, count: int) -> list[AuthenticatedUser]:
    return [create_authenticated_user(client, settings) for _ in range(count)]


def test_the_organizer_and_a_going_participant_read_the_same_chat_both_ways(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, member = _users(integration_client, integration_settings, 2)
    event_id, chat_id = _seed_chat(organizer.id)
    _seed_participation(event_id, member.id, "going")

    for user, role in ((organizer, "organizer"), (member, "participant")):
        by_event = _by_event(integration_client, user, event_id)
        by_id = _by_id(integration_client, user, chat_id)

        assert by_event.status_code == 200, by_event.text
        assert by_event.json() == by_id.json()
        body = by_event.json()
        assert_matches_contract_schema(body, "ChatResponse")
        assert body["chat_id"] == str(chat_id)
        assert body["event"]["event_id"] == str(event_id)
        assert body["event"]["title"] == "Board games night"
        assert body["state"] == "open"
        assert body["my_role"] == role
        assert body["composer"] == {"can_write": True, "block_reason": None, "max_length": 2000}
        assert body["organizer_blocked"] is False
        assert body["unread_count"] == 0
        assert body["last_read_message_id"] is None


def test_the_unread_count_follows_the_marker_and_the_formula(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, me, other, blocked = _users(integration_client, integration_settings, 4)
    event_id, chat_id = _seed_chat(organizer.id)
    for user in (me, other, blocked):
        _seed_participation(event_id, user.id, "going")
    _seed_block(me.id, blocked.id)
    _seed_block(other.id, me.id)  # a block of the caller by someone else changes nothing
    read, *_ = _seed_messages(
        chat_id,
        _user_message(other.id, 1),  # before the marker
        _user_message(other.id, 3),  # counted
        _user_message(organizer.id, 4),  # counted
        _user_message(me.id, 5),  # own
        _user_message(blocked.id, 6),  # author the caller blocked
        _user_message(other.id, 7, status="hidden_pending_review", hidden_at=BASE),
        _user_message(other.id, 8, status="removed_by_moderator", removed_at=BASE),
        {"kind": "system", "system_event": "event_cancelled", "created_at": BASE},
    )
    _seed_marker(chat_id, me.id, read, minutes=1)

    body = _by_event(integration_client, me, event_id).json()

    assert body["unread_count"] == 2
    assert body["last_read_message_id"] == str(read)
    # Without a marker every sent message of another author is unread, except those of the
    # authors the caller blocked: `other` blocked `me`, so the organizer's and `blocked`'s count.
    assert _by_id(integration_client, other, chat_id).json()["unread_count"] == 2


def test_a_participant_who_blocked_the_organizer_gets_the_banner_flag(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer, member = _users(integration_client, integration_settings, 2)
    event_id, chat_id = _seed_chat(organizer.id)
    _seed_participation(event_id, member.id, "going")
    _seed_block(member.id, organizer.id)
    _seed_messages(chat_id, _user_message(organizer.id, 1))

    body = _by_id(integration_client, member, chat_id).json()

    assert body["organizer_blocked"] is True
    assert body["unread_count"] == 0
    assert _by_id(integration_client, organizer, chat_id).json()["organizer_blocked"] is False


@pytest.mark.parametrize(
    "chat_values",
    [
        {"state": "read_only", "read_only_since": BASE},
        {"frozen_at": BASE},
    ],
    ids=["read_only", "frozen"],
)
def test_a_closed_chat_has_a_closed_composer_and_no_unread(
    integration_client: TestClient, integration_settings: Any, chat_values: dict[str, Any]
) -> None:
    organizer, member = _users(integration_client, integration_settings, 2)
    event_id, chat_id = _seed_chat(organizer.id, **chat_values)
    _seed_participation(event_id, member.id, "going")
    _seed_messages(chat_id, _user_message(organizer.id, 1))

    body = _by_event(integration_client, member, event_id).json()

    assert body["state"] == "read_only"
    assert body["composer"] == {
        "can_write": False,
        "block_reason": "chat_closed",
        "max_length": 2000,
    }
    assert body["unread_count"] == 0
    assert_matches_contract_schema(body, "ChatResponse")


@pytest.mark.parametrize("status", ["pending", "left", None])
def test_users_who_are_not_going_get_members_only(
    integration_client: TestClient, integration_settings: Any, status: str | None
) -> None:
    organizer, outsider = _users(integration_client, integration_settings, 2)
    event_id, chat_id = _seed_chat(organizer.id)
    if status is not None:
        _seed_participation(event_id, outsider.id, status)

    for response in (
        _by_event(integration_client, outsider, event_id),
        _by_id(integration_client, outsider, chat_id),
    ):
        assert_error_response(response, status=403, error_code="CHAT_MEMBERS_ONLY")
        assert "Board games night" not in response.text


def test_a_missing_or_deleted_chat_is_not_found(
    integration_client: TestClient, integration_settings: Any
) -> None:
    (organizer,) = _users(integration_client, integration_settings, 1)
    event_id, chat_id = _seed_chat(organizer.id, state="deleted", deleted_at=BASE)

    for response in (
        _by_event(integration_client, organizer, event_id),
        _by_id(integration_client, organizer, chat_id),
        _by_event(integration_client, organizer, uuid4()),
        _by_id(integration_client, organizer, uuid4()),
    ):
        assert_error_response(response, status=404, error_code="CHAT_NOT_FOUND")


def test_an_anonymous_caller_is_refused(integration_client: TestClient) -> None:
    response = integration_client.get(f"/v1/chats/{uuid4()}")

    assert response.status_code == 401


def test_the_repository_reads_chats_markers_and_unread_counts() -> None:
    organizer, me, other, blocked = uuid4(), uuid4(), uuid4(), uuid4()

    async def operation(session: Any) -> None:
        chat = ChatModel(
            event_id=uuid4(),
            organizer_id=organizer,
            event_end_at=BASE,
            read_only_at=BASE + timedelta(days=7),
        )
        session.add(chat)
        await session.flush()
        first = ChatMessageModel(chat_id=chat.id, **_user_message(other, 1))
        session.add_all(
            [
                first,
                ChatMessageModel(chat_id=chat.id, **_user_message(other, 2)),
                ChatMessageModel(chat_id=chat.id, **_user_message(blocked, 3)),
                ChatMessageModel(chat_id=chat.id, **_user_message(me, 4)),
            ]
        )
        await session.flush()
        session.add(
            ChatReadMarkerModel(
                chat_id=chat.id,
                user_id=me,
                last_read_message_id=first.id,
                last_read_created_at=first.created_at,
            )
        )
        await session.commit()
        repository = SqlAlchemyChatRepository(session)

        by_id = await repository.get_chat(chat.id)
        assert by_id is not None and by_id.event_id == chat.event_id
        assert by_id.state == "open"
        assert await repository.get_chat_by_event(chat.event_id) == by_id
        assert await repository.get_chat(uuid4()) is None
        assert await repository.get_chat_by_event(uuid4()) is None

        marker = await repository.get_read_marker(chat.id, me)
        assert marker is not None and marker.last_read_message_id == first.id
        assert await repository.get_read_marker(chat.id, other) is None

        assert await repository.count_unread_messages(chat.id, me, None, frozenset()) == 3
        assert await repository.count_unread_messages(chat.id, me, None, {blocked}) == 2
        assert await repository.count_unread_messages(chat.id, me, first.created_at, {blocked}) == 1
        assert await repository.count_unread_messages(uuid4(), me, None, ()) == 0

    run_db_operation(operation)
