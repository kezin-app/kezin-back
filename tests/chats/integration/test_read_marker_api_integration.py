"""`PUT /v1/chats/{chat_id}/read-marker` through the real app, PostgreSQL, Redis and the real
participations and blocks readers, the real `ChatUnreadReader`, and the repository methods they
rely on (story 19-6; BRQ-09 S1, R4, R8, AC11, AC12; BRQ-08 R7, AC12)."""

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis as SyncRedis
from sqlalchemy import select

from app.common.contracts.chat_unread import ChatState, ChatUnreadInfo
from app.core.dependencies import get_chat_unread_reader
from app.core.outbox.models import OutboxEventModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.chats.domain.entities import ChatReadMarker
from app.modules.chats.infrastructure.persistence.sqlalchemy_chat_message_repository import (
    SqlAlchemyChatMessageRepository,
)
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


def _seed_going(event_id: UUID, user_id: UUID) -> None:
    async def operation(session: Any) -> None:
        session.add(
            ParticipationModel(
                event_id=event_id,
                user_id=user_id,
                status="going",
                join_path="open",
                joined_at=BASE,
                created_at=BASE,
            )
        )
        await session.commit()

    run_db_operation(operation)


def _seed_block(blocker: UUID, blocked: UUID) -> None:
    async def operation(session: Any) -> None:
        session.add(BlockModel(blocker_id=blocker, blocked_id=blocked, created_at=BASE))
        await session.commit()

    run_db_operation(operation)


def _user_message(author: UUID, minutes: int, **values: Any) -> dict[str, Any]:
    return {
        "kind": "user",
        "author_id": author,
        "text": "hello",
        "created_at": BASE + timedelta(minutes=minutes),
        **values,
    }


def _system_message(minutes: int) -> dict[str, Any]:
    return {
        "kind": "system",
        "system_event": "event_cancelled",
        "created_at": BASE + timedelta(minutes=minutes),
    }


def _seed_messages(chat_id: UUID, *rows: dict[str, Any]) -> list[UUID]:
    async def operation(session: Any) -> list[UUID]:
        models = [ChatMessageModel(chat_id=chat_id, **row) for row in rows]
        session.add_all(models)
        await session.commit()
        return [model.id for model in models]

    return run_db_operation(operation)


def _marker(chat_id: UUID, user_id: UUID) -> ChatReadMarkerModel | None:
    async def operation(session: Any) -> ChatReadMarkerModel | None:
        return await session.get(ChatReadMarkerModel, (chat_id, user_id))

    return run_db_operation(operation)


def _moved_events() -> list[OutboxEventModel]:
    async def operation(session: Any) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel)
            .where(OutboxEventModel.name == "chats.read_marker.moved")
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return list(rows)

    return run_db_operation(operation)


def _mark(client: TestClient, user: AuthenticatedUser, chat_id: UUID | str, message: Any) -> Any:
    return client.put(
        f"/v1/chats/{chat_id}/read-marker",
        json={"last_read_message_id": str(message)},
        headers=auth_headers(user.access_token),
    )


@pytest.fixture
def sync_redis(integration_settings: Any) -> Iterator[SyncRedis]:
    redis = SyncRedis.from_url(integration_settings.redis_url)
    try:
        yield redis
    finally:
        redis.close()


class _Room:
    """An organizer, a going member and an open chat with messages."""

    def __init__(self, client: TestClient, settings: Any, **chat_values: Any) -> None:
        self.organizer, self.member = (create_authenticated_user(client, settings) for _ in "ab")
        self.event_id, self.chat_id = _seed_chat(self.organizer.id, **chat_values)
        _seed_going(self.event_id, self.member.id)


@pytest.fixture
def room(integration_client: TestClient, integration_settings: Any) -> _Room:
    return _Room(integration_client, integration_settings)


def _frames(pubsub: Any) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        message = pubsub.get_message(timeout=0.2)
        if message is None:
            if frames:
                break
            continue
        frames.append(json.loads(message["data"]))
    return frames


def test_the_marker_moves_forward_returns_the_count_and_emits_once_per_move(
    integration_client: TestClient, room: _Room, sync_redis: SyncRedis
) -> None:
    first, second, third = _seed_messages(
        room.chat_id,
        _user_message(room.organizer.id, 1),
        _user_message(room.organizer.id, 2),
        _user_message(room.organizer.id, 3),
    )
    pubsub = sync_redis.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(f"chats:user:{room.member.id}")
    assert pubsub.get_message(timeout=1.0) is None

    response = _mark(integration_client, room.member, room.chat_id, second)

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "ChatReadMarkerResponse")
    assert body == {
        "chat_id": str(room.chat_id),
        "last_read_message_id": str(second),
        "unread_count": 1,
    }
    (frame,) = _frames(pubsub)
    assert_matches_contract_schema(frame, "ChatSocketUnreadChangedFrame")
    assert frame["unread_count"] == 1 and frame["event_id"] == str(room.event_id)

    older = _mark(integration_client, room.member, room.chat_id, first)
    same = _mark(integration_client, room.member, room.chat_id, second)

    for unchanged in (older, same):
        assert unchanged.status_code == 200
        assert unchanged.json()["last_read_message_id"] == str(second)
    assert _frames(pubsub) == []
    assert _mark(integration_client, room.member, room.chat_id, third).json()["unread_count"] == 0
    marker = _marker(room.chat_id, room.member.id)
    assert marker is not None and marker.last_read_message_id == third
    events = _moved_events()
    assert [event.payload["last_read_message_id"] for event in events] == [str(second), str(third)]
    assert events[0].aggregate_id == room.chat_id
    assert events[0].payload == {
        "chat_id": str(room.chat_id),
        "event_id": str(room.event_id),
        "user_id": str(room.member.id),
        "last_read_message_id": str(second),
        "unread_count": 1,
    }


def test_the_count_excludes_own_system_hidden_removed_and_blocked_authors_messages(
    integration_client: TestClient, integration_settings: Any, room: _Room
) -> None:
    blocked = create_authenticated_user(integration_client, integration_settings)
    _seed_going(room.event_id, blocked.id)
    _seed_block(room.member.id, blocked.id)
    (start, *_) = _seed_messages(
        room.chat_id,
        _system_message(0),
        _user_message(room.organizer.id, 1),
        _user_message(room.member.id, 2),
        _user_message(blocked.id, 3),
        _system_message(4),
        _user_message(room.organizer.id, 5, status="hidden_pending_review"),
        _user_message(room.organizer.id, 6, status="removed_by_moderator"),
        _user_message(room.organizer.id, 7),
    )

    response = _mark(integration_client, room.member, room.chat_id, start)

    assert response.status_code == 200
    assert response.json()["unread_count"] == 2
    view = integration_client.get(
        f"/v1/chats/{room.chat_id}", headers=auth_headers(room.member.access_token)
    ).json()
    assert view["unread_count"] == 2  # AC11: the chat view and the marker agree


def test_a_hidden_a_blocked_authors_and_another_chats_message_are_not_found(
    integration_client: TestClient, integration_settings: Any, room: _Room
) -> None:
    blocked = create_authenticated_user(integration_client, integration_settings)
    _seed_block(room.member.id, blocked.id)
    hidden, of_blocked = _seed_messages(
        room.chat_id,
        _user_message(room.organizer.id, 1, status="hidden_pending_review"),
        _user_message(blocked.id, 2),
    )
    _, other_chat = _seed_chat(room.organizer.id)
    (elsewhere,) = _seed_messages(other_chat, _user_message(room.organizer.id, 3))

    for message in (hidden, of_blocked, elsewhere, uuid4()):
        response = _mark(integration_client, room.member, room.chat_id, message)
        assert_error_response(response, status=404, error_code="CHAT_MESSAGE_NOT_FOUND")
    assert _marker(room.chat_id, room.member.id) is None


@pytest.mark.parametrize(
    "chat_values",
    [{"state": "read_only", "read_only_since": BASE}, {"frozen_at": BASE}],
)
def test_a_read_only_or_frozen_chat_takes_the_marker_with_zero_unread(
    integration_client: TestClient, integration_settings: Any, chat_values: dict[str, Any]
) -> None:
    room = _Room(integration_client, integration_settings, **chat_values)
    first, _ = _seed_messages(
        room.chat_id, _user_message(room.organizer.id, 1), _user_message(room.organizer.id, 2)
    )

    response = _mark(integration_client, room.member, room.chat_id, first)

    assert response.status_code == 200
    assert response.json()["unread_count"] == 0
    assert _marker(room.chat_id, room.member.id) is not None


def test_a_non_member_a_missing_chat_and_a_deleted_chat_are_refused(
    integration_client: TestClient, integration_settings: Any, room: _Room
) -> None:
    (message,) = _seed_messages(room.chat_id, _user_message(room.organizer.id, 1))
    stranger = create_authenticated_user(integration_client, integration_settings)
    deleted = _Room(integration_client, integration_settings, state="deleted", deleted_at=BASE)

    assert_error_response(
        _mark(integration_client, stranger, room.chat_id, message),
        status=403,
        error_code="CHAT_MEMBERS_ONLY",
    )
    assert_error_response(
        _mark(integration_client, room.member, uuid4(), message),
        status=404,
        error_code="CHAT_NOT_FOUND",
    )
    assert_error_response(
        _mark(integration_client, deleted.member, deleted.chat_id, message),
        status=404,
        error_code="CHAT_NOT_FOUND",
    )


def test_without_a_token_the_marker_is_unauthorized(integration_client: TestClient) -> None:
    response = integration_client.put(
        f"/v1/chats/{uuid4()}/read-marker", json={"last_read_message_id": str(uuid4())}
    )

    assert response.status_code == 401


def test_the_chat_unread_reader_gives_plans_the_count_of_the_chat_view(
    integration_client: TestClient, integration_settings: Any, room: _Room
) -> None:
    blocked = create_authenticated_user(integration_client, integration_settings)
    _seed_block(room.member.id, blocked.id)
    first, *_ = _seed_messages(
        room.chat_id,
        _user_message(room.organizer.id, 1),
        _user_message(room.organizer.id, 2),
        _user_message(blocked.id, 3),
        _system_message(4),
    )
    read_only_event, read_only_chat = _seed_chat(
        room.organizer.id, state="read_only", read_only_since=BASE
    )
    _seed_messages(read_only_chat, _user_message(room.organizer.id, 1))
    deleted_event, _ = _seed_chat(room.organizer.id, state="deleted", deleted_at=BASE)
    _mark(integration_client, room.member, room.chat_id, first)

    async def operation(session: Any) -> Any:
        return await get_chat_unread_reader(session).get_unread(
            room.member.id, [room.event_id, read_only_event, deleted_event, uuid4()]
        )

    unread = run_db_operation(operation)

    assert unread == {
        room.event_id: ChatUnreadInfo(room.event_id, room.chat_id, ChatState.OPEN, 1),
        read_only_event: ChatUnreadInfo(read_only_event, read_only_chat, ChatState.READ_ONLY, 0),
    }
    view = integration_client.get(
        f"/v1/chats/events/{room.event_id}/chat", headers=auth_headers(room.member.access_token)
    ).json()
    assert view["unread_count"] == 1  # AC11


def test_the_repository_moves_markers_forward_and_counts_unread_per_chat() -> None:
    organizer, me, other, blocked = uuid4(), uuid4(), uuid4(), uuid4()

    async def operation(session: Any) -> None:
        chats = [
            ChatModel(
                event_id=uuid4(),
                organizer_id=organizer,
                event_end_at=BASE,
                read_only_at=BASE + timedelta(days=7),
            )
            for _ in range(3)
        ]
        session.add_all(chats)
        await session.flush()
        marked, unmarked, empty = chats
        rows = [
            ChatMessageModel(chat_id=marked.id, **_user_message(other, 1)),
            ChatMessageModel(chat_id=marked.id, **_user_message(other, 2)),
            ChatMessageModel(chat_id=marked.id, **_user_message(blocked, 3)),
            ChatMessageModel(chat_id=marked.id, **_user_message(me, 4)),
            ChatMessageModel(chat_id=marked.id, **_system_message(5)),
            ChatMessageModel(
                chat_id=marked.id, **_user_message(other, 6, status="hidden_pending_review")
            ),
            ChatMessageModel(
                chat_id=marked.id, **_user_message(other, 7, status="removed_by_moderator")
            ),
            ChatMessageModel(chat_id=unmarked.id, **_user_message(other, 1)),
            ChatMessageModel(chat_id=unmarked.id, **_system_message(2)),
            ChatMessageModel(chat_id=unmarked.id, **_user_message(blocked, 3)),
        ]
        session.add_all(rows)
        await session.commit()
        first, second = rows[0], rows[1]
        repository = SqlAlchemyChatRepository(session)

        history = SqlAlchemyChatMessageRepository(session)
        message = await history.get_visible_message(marked.id, first.id, excluded_author_ids=())
        assert message is not None and (message.id, message.created_at) == (
            first.id,
            first.created_at,
        )
        system = await history.get_visible_message(
            marked.id, rows[4].id, excluded_author_ids={blocked, other}
        )
        assert system is not None and system.author_id is None
        removed = await history.get_visible_message(marked.id, rows[6].id, excluded_author_ids=())
        assert removed is not None and removed.text is None
        for chat_id, message_id, excluded in (
            (marked.id, rows[5].id, ()),  # hidden at triage
            (marked.id, rows[2].id, {blocked}),  # an author the caller blocked
            (unmarked.id, first.id, ()),  # another chat's message
            (marked.id, uuid4(), ()),
        ):
            assert (
                await history.get_visible_message(chat_id, message_id, excluded_author_ids=excluded)
                is None
            )

        def marker(row: ChatMessageModel) -> ChatReadMarker:
            return ChatReadMarker(marked.id, me, row.id, row.created_at, BASE)

        assert await repository.move_read_marker(marker(second)) is True
        assert await repository.move_read_marker(marker(first)) is False
        assert await repository.move_read_marker(marker(second)) is False
        await session.commit()
        stored = await repository.get_read_marker(marked.id, me)
        assert stored is not None and stored.last_read_message_id == second.id

        everyone = {marked.id, unmarked.id, empty.id}
        assert await repository.count_unread_by_chat(me, everyone, frozenset()) == {
            marked.id: 1,
            unmarked.id: 2,
        }
        assert await repository.count_unread_by_chat(me, everyone, {blocked}) == {unmarked.id: 1}
        assert await repository.count_unread_by_chat(other, everyone, ()) == {
            marked.id: 2,
            unmarked.id: 1,
        }
        assert await repository.count_unread_by_chat(me, [], ()) == {}
        assert (
            await repository.count_unread_messages(marked.id, me, second.created_at, ()) == 1
        )  # the single-chat count of the same formula

        found = await repository.list_chats_by_event_ids({marked.event_id, empty.event_id, uuid4()})
        assert {chat.id for chat in found} == {marked.id, empty.id}
        assert await repository.list_chats_by_event_ids([]) == []

        assert await repository.move_read_marker(marker(rows[6])) is True
        await session.commit()
        moved = await repository.get_read_marker(marked.id, me)
        assert moved is not None and moved.last_read_message_id == rows[6].id

    run_db_operation(operation)
