"""`POST /v1/chats/{chat_id}/messages` through the real app, PostgreSQL, Redis and the real
participations and blocks readers (story 19-5; BRQ-09 S1, A3-A7, R2-R4, AC1, AC5-AC7; AD-13),
and the repository methods the send relies on."""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from redis import Redis as SyncRedis
from redis.asyncio import Redis
from sqlalchemy import select

from app.common.exceptions.base import DependencyUnavailableError
from app.core.outbox.models import OutboxEventModel
from app.core.redis import get_redis
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.chats.api.dependencies import get_chat_realtime_store
from app.modules.chats.application.mappers.chat_message_mapper import utc_text
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from app.modules.chats.infrastructure.redis.redis_chat_realtime_store import (
    RedisChatRealtimeStore,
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
TEXT = "meet at the north gate"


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


def _messages(chat_id: UUID) -> list[ChatMessageModel]:
    async def operation(session: Any) -> list[ChatMessageModel]:
        rows = await session.scalars(
            select(ChatMessageModel)
            .where(ChatMessageModel.chat_id == chat_id)
            .order_by(ChatMessageModel.created_at)
        )
        return list(rows)

    return run_db_operation(operation)


def _sent_events() -> list[OutboxEventModel]:
    async def operation(session: Any) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel).where(OutboxEventModel.name == "chats.message.sent")
        )
        return list(rows)

    return run_db_operation(operation)


def _send(
    client: TestClient,
    user: AuthenticatedUser,
    chat_id: UUID | str,
    text: str = TEXT,
    key: UUID | None = None,
) -> Any:
    return client.post(
        f"/v1/chats/{chat_id}/messages",
        json={"text": text},
        headers={**auth_headers(user.access_token), "Idempotency-Key": str(key or uuid4())},
    )


@pytest.fixture
def sync_redis(integration_settings: Any) -> Iterator[SyncRedis]:
    redis = SyncRedis.from_url(integration_settings.redis_url)
    try:
        yield redis
    finally:
        redis.close()


class _Room:
    """An organizer, two going participants and an open chat."""

    def __init__(self, client: TestClient, settings: Any) -> None:
        self.organizer, self.member, self.other = (
            create_authenticated_user(client, settings) for _ in range(3)
        )
        self.event_id, self.chat_id = _seed_chat(self.organizer.id)
        _seed_going(self.event_id, self.member.id)
        _seed_going(self.event_id, self.other.id)


@pytest.fixture
def room(integration_client: TestClient, integration_settings: Any) -> _Room:
    return _Room(integration_client, integration_settings)


def _go_online(redis: SyncRedis, user_id: UUID, chat_id: UUID) -> None:
    """What the socket of story 19-8 writes: a live socket subscribed to the chat (D-CHT-20)."""
    expires = int((time.time() + 60) * 1000)
    redis.zadd(f"chats:presence:{chat_id}", {f"{user_id}:connection-1": expires})
    redis.sadd(f"chats:sockets:{user_id}", "connection-1")


def _listen(redis: SyncRedis, user_id: UUID) -> Any:
    pubsub = redis.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(f"chats:user:{user_id}")
    assert pubsub.get_message(timeout=1.0) is None  # the subscription is active
    return pubsub


def _frames(pubsub: Any) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    deadline = time.monotonic() + 3.0  # AC1: within 3 seconds
    while time.monotonic() < deadline:
        message = pubsub.get_message(timeout=0.2)
        if message is None:
            if frames:
                break
            continue
        frames.append(json.loads(message["data"]))
    return frames


def test_a_member_sends_and_the_message_and_event_commit_together(
    integration_client: TestClient, room: _Room, sync_redis: SyncRedis
) -> None:
    _go_online(sync_redis, room.other.id, room.chat_id)
    key = uuid4()

    response = _send(
        integration_client, room.member, room.chat_id, f"  {TEXT} https://kezin.kz ", key
    )

    assert response.status_code == 201
    body = response.json()
    assert_matches_contract_schema(body, "ChatSendMessageResponse")
    assert body["client_message_id"] == str(key)
    message = body["message"]
    assert message["text"] == f"{TEXT} https://kezin.kz"
    assert message["contains_link"] is True
    assert message["is_own"] is True
    assert message["author_is_organizer"] is False
    assert message["author"]["user_id"] == str(room.member.id)
    (row,) = _messages(room.chat_id)
    assert str(row.id) == message["message_id"]
    assert row.client_message_id == key
    assert row.text == f"{TEXT} https://kezin.kz"
    (event,) = _sent_events()
    assert event.aggregate_id == row.id
    assert event.payload == {
        "message_id": str(row.id),
        "chat_id": str(room.chat_id),
        "event_id": str(room.event_id),
        "author_id": str(room.member.id),
        "preview": f"{TEXT} https://kezin.kz"[:60],
        "offline_recipient_ids": [str(room.organizer.id)],
        "created_at": utc_text(row.created_at),
    }


def test_online_members_get_the_message_except_those_who_blocked_the_author(
    integration_client: TestClient, room: _Room, sync_redis: SyncRedis
) -> None:
    _seed_block(room.other.id, room.member.id)
    _go_online(sync_redis, room.organizer.id, room.chat_id)
    _go_online(sync_redis, room.other.id, room.chat_id)
    organizer_channel = _listen(sync_redis, room.organizer.id)
    blocker_channel = _listen(sync_redis, room.other.id)
    author_channel = _listen(sync_redis, room.member.id)

    response = _send(integration_client, room.member, room.chat_id)

    assert response.status_code == 201
    organizer_frames = _frames(organizer_channel)
    assert [frame["type"] for frame in organizer_frames] == ["message_created", "unread_changed"]
    created, unread = organizer_frames
    assert_matches_contract_schema(created, "ChatSocketMessageCreatedFrame")
    assert_matches_contract_schema(unread, "ChatSocketUnreadChangedFrame")
    assert created["message"]["is_own"] is False
    assert created["message"]["message_id"] == response.json()["message"]["message_id"]
    assert unread["unread_count"] == 1
    assert unread["event_id"] == str(room.event_id)
    (own,) = _frames(author_channel)
    assert own["type"] == "message_created"
    assert own["message"]["is_own"] is True
    assert _frames(blocker_channel) == []  # AC7: nothing reaches a member who blocked the author


def test_a_replay_with_the_same_key_answers_200_with_the_stored_message(
    integration_client: TestClient, room: _Room
) -> None:
    key = uuid4()
    first = _send(integration_client, room.member, room.chat_id, key=key)

    replay = _send(integration_client, room.member, room.chat_id, key=key)

    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert len(_messages(room.chat_id)) == 1
    assert len(_sent_events()) == 1


def test_the_same_key_with_another_text_is_refused(
    integration_client: TestClient, room: _Room
) -> None:
    key = uuid4()
    assert _send(integration_client, room.member, room.chat_id, key=key).status_code == 201

    response = _send(integration_client, room.member, room.chat_id, "another text", key)

    assert_error_response(response, status=409, error_code="IDEMPOTENCY_KEY_REUSED")
    assert len(_messages(room.chat_id)) == 1


def test_a_concurrent_duplicate_stores_one_message(
    integration_client: TestClient, room: _Room
) -> None:
    key = uuid4()
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda _: _send(integration_client, room.member, room.chat_id, key=key), range(2)
            )
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses in ([200, 201], [201, 409])
    if 409 in statuses:
        (refused,) = [r for r in responses if r.status_code == 409]
        assert_error_response(refused, status=409, error_code="IDEMPOTENCY_KEY_IN_PROGRESS")
    assert len(_messages(room.chat_id)) == 1
    assert len(_sent_events()) == 1


def test_the_11th_message_in_a_minute_is_refused_and_the_pause_holds(
    integration_client: TestClient, room: _Room, sync_redis: SyncRedis
) -> None:
    for _ in range(10):
        assert _send(integration_client, room.member, room.chat_id).status_code == 201
    before = datetime.now(UTC)

    eleventh = _send(integration_client, room.member, room.chat_id)

    body = assert_error_response(eleventh, status=429, error_code="CHAT_RATE_LIMITED")
    retry_at = datetime.fromisoformat(body["details"]["retry_at"])
    assert before + timedelta(seconds=58) <= retry_at <= before + timedelta(seconds=62)
    # The window empties, the pause stays: a send is refused until the pause ends (A6).
    sync_redis.delete(f"chats:rate:{room.member.id}")
    during_pause = _send(integration_client, room.member, room.chat_id)
    assert_error_response(during_pause, status=429, error_code="CHAT_RATE_LIMITED")
    # The limit is per author: the organizer still writes.
    assert _send(integration_client, room.organizer, room.chat_id).status_code == 201
    assert len(_messages(room.chat_id)) == 11


def test_a_read_only_chat_and_a_frozen_chat_refuse_the_message(
    integration_client: TestClient, integration_settings: Any
) -> None:
    organizer = create_authenticated_user(integration_client, integration_settings)
    _, read_only = _seed_chat(organizer.id, state="read_only", read_only_since=BASE)
    _, frozen = _seed_chat(organizer.id, frozen_at=BASE)

    for chat_id in (read_only, frozen):
        response = _send(integration_client, organizer, chat_id)
        assert_error_response(response, status=409, error_code="CHAT_READ_ONLY")
        assert _messages(chat_id) == []


def test_a_blank_text_is_invalid_and_an_over_long_one_fails_the_contract_schema(
    integration_client: TestClient, room: _Room
) -> None:
    blank = _send(integration_client, room.member, room.chat_id, "   \n ")
    assert_error_response(blank, status=422, error_code="CHAT_MESSAGE_INVALID_LENGTH")

    too_long = _send(integration_client, room.member, room.chat_id, "a" * 2001)
    assert_error_response(too_long, status=422, error_code="VALIDATION_FAILED")
    assert _messages(room.chat_id) == []


def test_a_non_member_and_an_unknown_chat_are_refused(
    integration_client: TestClient, integration_settings: Any, room: _Room
) -> None:
    stranger = create_authenticated_user(integration_client, integration_settings)

    assert_error_response(
        _send(integration_client, stranger, room.chat_id),
        status=403,
        error_code="CHAT_MEMBERS_ONLY",
    )
    assert_error_response(
        _send(integration_client, stranger, uuid4()), status=404, error_code="CHAT_NOT_FOUND"
    )
    assert _messages(room.chat_id) == []


def test_without_a_token_the_send_is_unauthorized(
    integration_client: TestClient, room: _Room
) -> None:
    response = integration_client.post(
        f"/v1/chats/{room.chat_id}/messages",
        json={"text": TEXT},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 401


class _PublishFailsStore(RedisChatRealtimeStore):
    async def publish(self, frames: Any) -> None:
        raise DependencyUnavailableError("redis")


def test_a_redis_failure_after_commit_keeps_the_message_and_the_send_succeeds(
    integration_client: TestClient, room: _Room, caplog: pytest.LogCaptureFixture
) -> None:
    def failing_store(redis: Redis = Depends(get_redis)) -> ChatRealtimeStore:
        return _PublishFailsStore(redis)

    integration_client.app.dependency_overrides[get_chat_realtime_store] = failing_store  # type: ignore[attr-defined]
    try:
        response = _send(integration_client, room.member, room.chat_id)
    finally:
        integration_client.app.dependency_overrides.pop(get_chat_realtime_store)  # type: ignore[attr-defined]

    assert response.status_code == 201
    assert len(_messages(room.chat_id)) == 1
    assert len(_sent_events()) == 1
    assert "chat_fan_out_failed dependency=redis" in caplog.text
    assert TEXT not in caplog.text  # message text is never logged


def test_with_redis_unreachable_the_send_commits_with_every_other_member_offline(
    integration_client: TestClient, room: _Room
) -> None:
    def unreachable_store() -> ChatRealtimeStore:
        return RedisChatRealtimeStore(
            Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2, socket_timeout=0.2)
        )

    integration_client.app.dependency_overrides[get_chat_realtime_store] = unreachable_store  # type: ignore[attr-defined]
    try:
        response = _send(integration_client, room.member, room.chat_id)
    finally:
        integration_client.app.dependency_overrides.pop(get_chat_realtime_store)  # type: ignore[attr-defined]

    assert response.status_code == 201
    (event,) = _sent_events()
    assert sorted(event.payload["offline_recipient_ids"]) == sorted(
        [str(room.organizer.id), str(room.other.id)]
    )


def test_the_author_message_times_and_the_locked_chat_read(
    integration_client: TestClient, room: _Room
) -> None:
    author = room.member.id
    since = BASE - timedelta(minutes=1)

    async def operation(session: Any) -> tuple[list[datetime], Any]:
        session.add_all(
            [
                ChatMessageModel(
                    chat_id=room.chat_id,
                    kind="user",
                    author_id=author,
                    text="in",
                    created_at=BASE + timedelta(seconds=seconds),
                )
                for seconds in (30, 10)
            ]
            + [
                ChatMessageModel(
                    chat_id=room.chat_id,
                    kind="user",
                    author_id=author,
                    text="too old",
                    created_at=since,
                ),
                ChatMessageModel(
                    chat_id=room.chat_id,
                    kind="user",
                    author_id=room.other.id,
                    text="someone else",
                    created_at=BASE,
                ),
            ]
        )
        await session.commit()
        repository = SqlAlchemyChatRepository(session)
        times = list(await repository.list_author_message_times_since(author, since))
        locked = await repository.get_chat(room.chat_id, for_update=True)
        await session.rollback()
        return times, locked

    times, locked = run_db_operation(operation)

    assert times == [BASE + timedelta(seconds=10), BASE + timedelta(seconds=30)]
    assert locked is not None and locked.id == room.chat_id


def test_the_redis_store_counts_presence_sockets_and_the_send_limit(
    integration_settings: Any,
) -> None:
    import asyncio

    chat_id, online, stale, offline = uuid4(), uuid4(), uuid4(), uuid4()
    now = datetime.now(UTC)
    now_ms = int(now.timestamp() * 1000)

    async def scenario() -> None:
        redis = Redis.from_url(integration_settings.redis_url)
        store = RedisChatRealtimeStore(redis)
        try:
            await redis.zadd(
                f"chats:presence:{chat_id}",
                {f"{online}:a": now_ms + 30_000, f"{stale}:b": now_ms - 1},
            )
            await redis.sadd(f"chats:sockets:{online}", "a")
            assert await store.list_present_user_ids(
                chat_id, [online, stale, offline], now=now
            ) == frozenset({online})
            assert await store.list_connected_user_ids([online, offline]) == frozenset({online})
            assert await store.list_present_user_ids(chat_id, [], now=now) == frozenset()

            author = uuid4()
            window, pause = timedelta(minutes=1), timedelta(seconds=60)
            for second in range(10):
                assert (
                    await store.hit_send_rate(
                        author,
                        now=now + timedelta(seconds=second),
                        limit=10,
                        window=window,
                        pause=pause,
                    )
                    is None
                )
            eleventh = now + timedelta(seconds=10)
            retry_at = await store.hit_send_rate(
                author, now=eleventh, limit=10, window=window, pause=pause
            )
            assert retry_at == datetime.fromtimestamp(
                (int(eleventh.timestamp() * 1000) + 60_000) / 1000, UTC
            )
            # After the window has moved on, the pause still refuses.
            later = now + timedelta(seconds=40)
            assert (
                await store.hit_send_rate(author, now=later, limit=10, window=window, pause=pause)
                is not None
            )

            pubsub = redis.pubsub(ignore_subscribe_messages=True)
            await pubsub.subscribe(f"chats:user:{online}")
            assert await pubsub.get_message(timeout=1.0) is None  # the subscribe confirmation
            await store.publish([RealtimeFrame(online, {"type": "unread_changed", "n": 1})])
            message = await pubsub.get_message(timeout=2.0)
            assert message is not None
            assert json.loads(message["data"]) == {"type": "unread_changed", "n": 1}
            await pubsub.aclose()
        finally:
            await redis.aclose()

    asyncio.run(scenario())
