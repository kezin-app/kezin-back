"""`/v1/chats/ws` through the real app, PostgreSQL, Redis pub/sub and the real participations,
blocks and auth readers (story 19-8; BRQ-09 S1, A2, A7, R1, R4, R8, AC1, AC3, AC7, AC12; AD-13).

Delivery is asserted with a timeout, never with a sleep: every receive runs in a worker thread
and fails the test when no frame arrives within `RECEIVE_TIMEOUT_SECONDS`.
"""

import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from redis import Redis as SyncRedis
from sqlalchemy import select
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.common.authorization.enums import UserRole, UserStatus
from app.core.outbox.models import OutboxEventModel
from app.modules.chats.api.dependencies import ChatSocketDeps, get_chat_socket_deps
from app.modules.chats.application.dto import SocketLimits
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import ChatModel
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from tests.factories.events import seed_event
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    open_session,
    run_db_operation,
    set_user_role_and_status,
)

pytestmark = pytest.mark.integration

RECEIVE_TIMEOUT_SECONDS = 5.0
BASE = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
WS_PATH = "/v1/chats/ws"


@pytest.fixture
def receiver() -> Iterator[ThreadPoolExecutor]:
    executor = ThreadPoolExecutor(max_workers=4)
    try:
        yield executor
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


@pytest.fixture
def sync_redis(integration_settings: Any) -> Iterator[SyncRedis]:
    redis = SyncRedis.from_url(integration_settings.redis_url)
    try:
        yield redis
    finally:
        redis.close()


def _receive(executor: ThreadPoolExecutor, socket: WebSocketTestSession) -> dict[str, Any]:
    """The next frame, or a failure after the timeout; a close raises `WebSocketDisconnect`."""
    return executor.submit(socket.receive_json).result(timeout=RECEIVE_TIMEOUT_SECONDS)


def _close_code(executor: ThreadPoolExecutor, socket: WebSocketTestSession) -> int:
    with pytest.raises(WebSocketDisconnect) as closed:
        _receive(executor, socket)
    return closed.value.code


def _receive_until(
    executor: ThreadPoolExecutor, socket: WebSocketTestSession, frame_type: str
) -> list[dict[str, Any]]:
    """Frames up to and including the first of `frame_type`."""
    frames = [_receive(executor, socket)]
    while frames[-1]["type"] != frame_type:
        frames.append(_receive(executor, socket))
    return frames


def _seed_chat(organizer_id: UUID) -> tuple[UUID, UUID]:
    async def operation(session: Any) -> tuple[UUID, UUID]:
        event = await seed_event(session, organizer_id=organizer_id, title="Board games night")
        chat = ChatModel(
            event_id=event.id,
            organizer_id=organizer_id,
            event_end_at=event.end_at,
            read_only_at=event.end_at + timedelta(days=7),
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


def _sent_events() -> list[OutboxEventModel]:
    async def operation(session: Any) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel).where(OutboxEventModel.name == "chats.message.sent")
        )
        return list(rows)

    return run_db_operation(operation)


def _connect(client: TestClient, user: AuthenticatedUser | None = None, token: str | None = None):
    headers = auth_headers(token or user.access_token) if (user or token) else {}
    return client.websocket_connect(WS_PATH, headers=headers)


def _ready(executor: ThreadPoolExecutor, socket: WebSocketTestSession, user_id: UUID) -> None:
    frame = _receive(executor, socket)
    assert frame["type"] == "ready"
    assert frame["user_id"] == str(user_id)
    datetime.fromisoformat(frame["server_time"])


def _subscribe(
    executor: ThreadPoolExecutor, socket: WebSocketTestSession, chat_id: UUID
) -> dict[str, Any]:
    request_id = uuid4()
    socket.send_json({"type": "subscribe", "request_id": str(request_id), "chat_id": str(chat_id)})
    frame = _receive(executor, socket)
    assert frame["request_id"] == str(request_id)
    return frame


@pytest.fixture
def chat_world(
    integration_client: TestClient, integration_settings: Any
) -> tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID]:
    organizer = create_authenticated_user(integration_client, integration_settings)
    member = create_authenticated_user(integration_client, integration_settings)
    event_id, chat_id = _seed_chat(organizer.id)
    _seed_going(event_id, member.id)
    return organizer, member, event_id, chat_id


def test_a_socket_without_a_token_closes_with_4401(
    integration_client: TestClient, receiver: ThreadPoolExecutor
) -> None:
    with _connect(integration_client) as socket:
        assert _close_code(receiver, socket) == 4401


def test_a_socket_with_an_invalid_token_closes_with_4401(
    integration_client: TestClient, receiver: ThreadPoolExecutor
) -> None:
    with _connect(integration_client, token="not.a.jwt") as socket:
        assert _close_code(receiver, socket) == 4401


def test_a_restricted_session_closes_with_4403(
    integration_client: TestClient, integration_settings: Any, receiver: ThreadPoolExecutor
) -> None:
    suspended = create_authenticated_user(
        integration_client, integration_settings, status=UserStatus.SUSPENDED
    )

    with _connect(integration_client, suspended) as socket:
        assert _close_code(receiver, socket) == 4403


def test_the_sixth_socket_of_a_user_closes_with_4429_and_a_closed_one_frees_a_place(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    sync_redis: SyncRedis,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    sockets = [_connect(integration_client, user).__enter__() for _ in range(5)]
    try:
        for socket in sockets:
            _ready(receiver, socket, user.id)
        assert sync_redis.zcard(f"chats:sockets:{user.id}") == 5

        with _connect(integration_client, user) as sixth:
            assert _close_code(receiver, sixth) == 4429

        sockets.pop().__exit__(None, None, None)
        with _connect(integration_client, user) as replacement:
            _ready(receiver, replacement, user.id)
    finally:
        for socket in sockets:
            socket.__exit__(None, None, None)


def test_a_member_subscribes_and_a_non_member_gets_an_error_frame(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
    sync_redis: SyncRedis,
) -> None:
    _, member, event_id, chat_id = chat_world
    stranger = create_authenticated_user(integration_client, integration_settings)

    with _connect(integration_client, member) as socket:
        _ready(receiver, socket, member.id)
        subscribed = _subscribe(receiver, socket, chat_id)
        assert subscribed["type"] == "subscribed"
        assert subscribed["chat"]["chat_id"] == str(chat_id)
        assert subscribed["chat"]["event"]["event_id"] == str(event_id)
        assert subscribed["chat"]["my_role"] == "participant"
        presence = [
            member_id.decode()
            for member_id in sync_redis.zrange(f"chats:presence:{chat_id}", 0, -1)
        ]
        assert [entry.split(":")[0] for entry in presence] == [str(member.id)]

    with _connect(integration_client, stranger) as socket:
        _ready(receiver, socket, stranger.id)
        refused = _subscribe(receiver, socket, chat_id)
        assert refused["type"] == "error"
        assert refused["details"]["error_code"] == "CHAT_MEMBERS_ONLY"
        assert refused["details"]["status_code"] == 403
        assert refused["message"]


def test_a_rest_message_reaches_the_other_member_and_the_unread_count(
    integration_client: TestClient,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
) -> None:
    organizer, member, event_id, chat_id = chat_world

    with _connect(integration_client, member) as socket:
        _ready(receiver, socket, member.id)
        _subscribe(receiver, socket, chat_id)
        sent = integration_client.post(
            f"/v1/chats/{chat_id}/messages",
            json={"text": "see you at the gate"},
            headers={**auth_headers(organizer.access_token), "Idempotency-Key": str(uuid4())},
        )
        assert sent.status_code == 201

        created = _receive(receiver, socket)
        assert created["type"] == "message_created"
        assert created["chat_id"] == str(chat_id)
        assert created["message"]["message_id"] == sent.json()["message"]["message_id"]
        assert created["message"]["is_own"] is False
        unread = _receive(receiver, socket)
        assert unread == {
            "type": "unread_changed",
            "chat_id": str(chat_id),
            "event_id": str(event_id),
            "unread_count": 1,
        }

    (event,) = _sent_events()
    assert event.payload["offline_recipient_ids"] == []


def test_send_message_frame_is_acked_delivered_and_replayed(
    integration_client: TestClient,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
) -> None:
    organizer, member, _, chat_id = chat_world
    request_id, client_message_id = uuid4(), uuid4()
    frame = {
        "type": "send_message",
        "request_id": str(request_id),
        "chat_id": str(chat_id),
        "client_message_id": str(client_message_id),
        "text": "  running five minutes late  ",
    }

    with (
        _connect(integration_client, organizer) as sender,
        _connect(integration_client, member) as recipient,
    ):
        _ready(receiver, sender, organizer.id)
        _ready(receiver, recipient, member.id)
        _subscribe(receiver, recipient, chat_id)

        sender.send_json(frame)
        ack = _receive_until(receiver, sender, "message_ack")[-1]
        assert ack["request_id"] == str(request_id)
        assert ack["client_message_id"] == str(client_message_id)
        assert ack["message"]["text"] == "running five minutes late"
        assert ack["message"]["is_own"] is True
        created = _receive(receiver, recipient)
        assert created["message"]["message_id"] == ack["message"]["message_id"]

        sender.send_json({**frame, "request_id": str(uuid4())})
        replay = _receive_until(receiver, sender, "message_ack")[-1]
        assert replay["message"] == ack["message"]

        rest_retry = integration_client.post(
            f"/v1/chats/{chat_id}/messages",
            json={"text": frame["text"]},
            headers={
                **auth_headers(organizer.access_token),
                "Idempotency-Key": str(client_message_id),
            },
        )
        assert rest_retry.status_code == 200
        assert rest_retry.json()["message"] == ack["message"]

    assert len(_sent_events()) == 1


def test_send_message_frame_errors_echo_the_request_id(
    integration_client: TestClient,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
) -> None:
    organizer, _, _, chat_id = chat_world
    request_id = uuid4()

    with _connect(integration_client, organizer) as socket:
        _ready(receiver, socket, organizer.id)
        socket.send_json(
            {
                "type": "send_message",
                "request_id": str(request_id),
                "chat_id": str(chat_id),
                "client_message_id": str(uuid4()),
                "text": "   ",
            }
        )
        error = _receive(receiver, socket)
        assert error["type"] == "error"
        assert error["request_id"] == str(request_id)
        assert error["details"]["error_code"] == "CHAT_MESSAGE_INVALID_LENGTH"

        socket.send_json({"type": "send_message", "request_id": str(request_id)})
        invalid = _receive(receiver, socket)
        assert invalid["request_id"] == str(request_id)
        assert invalid["details"]["error_code"] == "VALIDATION_FAILED"
        assert "chat_id" in {item["field_name"] for item in invalid["details"]["field_errors"]}

        socket.send_text("not json")
        unparseable = _receive(receiver, socket)
        assert unparseable["request_id"] is None
        assert unparseable["details"]["error_code"] == "VALIDATION_FAILED"

    assert _sent_events() == []


def test_mark_read_answers_only_the_asking_socket(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
) -> None:
    organizer, member, event_id, chat_id = chat_world
    sent = integration_client.post(
        f"/v1/chats/{chat_id}/messages",
        json={"text": "doors open at seven"},
        headers={**auth_headers(organizer.access_token), "Idempotency-Key": str(uuid4())},
    )
    message_id = sent.json()["message"]["message_id"]
    second_device = open_session(integration_settings, member.id)
    request_id = uuid4()

    with (
        _connect(integration_client, member) as asking,
        _connect(integration_client, token=second_device.access_token) as other,
    ):
        _ready(receiver, asking, member.id)
        _ready(receiver, other, member.id)
        asking.send_json(
            {
                "type": "mark_read",
                "request_id": str(request_id),
                "chat_id": str(chat_id),
                "last_read_message_id": message_id,
            }
        )
        frames = _receive_until(receiver, asking, "read_marker_updated")
        assert frames[-1] == {
            "type": "read_marker_updated",
            "request_id": str(request_id),
            "marker": {
                "chat_id": str(chat_id),
                "last_read_message_id": message_id,
                "unread_count": 0,
            },
        }
        assert [frame["type"] for frame in frames].count("read_marker_updated") == 1

        unread = _receive(receiver, other)
        assert unread == {
            "type": "unread_changed",
            "chat_id": str(chat_id),
            "event_id": str(event_id),
            "unread_count": 0,
        }
        other.send_json({"type": "ping"})
        assert _receive(receiver, other)["type"] == "pong"
        asking.send_json({"type": "ping"})
        assert _receive(receiver, asking)["type"] == "pong"


def test_unsubscribe_stops_chat_frames_and_unread_changed_still_arrives(
    integration_client: TestClient,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
    sync_redis: SyncRedis,
) -> None:
    organizer, member, _, chat_id = chat_world

    with _connect(integration_client, member) as socket:
        _ready(receiver, socket, member.id)
        _subscribe(receiver, socket, chat_id)
        socket.send_json(
            {"type": "unsubscribe", "request_id": str(uuid4()), "chat_id": str(chat_id)}
        )
        socket.send_json({"type": "ping"})
        assert _receive(receiver, socket)["type"] == "pong"
        assert sync_redis.zcard(f"chats:presence:{chat_id}") == 0

        integration_client.post(
            f"/v1/chats/{chat_id}/messages",
            json={"text": "parking is behind the hall"},
            headers={**auth_headers(organizer.access_token), "Idempotency-Key": str(uuid4())},
        )
        assert _receive(receiver, socket)["type"] == "unread_changed"

    (event,) = _sent_events()
    assert event.payload["offline_recipient_ids"] == [str(member.id)]


def test_a_closed_socket_leaves_the_registry(
    integration_client: TestClient,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
    sync_redis: SyncRedis,
) -> None:
    _, member, _, chat_id = chat_world

    with _connect(integration_client, member) as socket:
        _ready(receiver, socket, member.id)
        _subscribe(receiver, socket, chat_id)

    def is_cleared() -> bool:
        return (
            sync_redis.zcard(f"chats:sockets:{member.id}") == 0
            and sync_redis.zcard(f"chats:presence:{chat_id}") == 0
        )

    _wait_for(is_cleared)


def _wait_for(condition: Callable[[], bool]) -> None:
    """Poll a condition the server reaches after the client left (no frame to wait on)."""
    deadline = datetime.now(UTC) + timedelta(seconds=RECEIVE_TIMEOUT_SECONDS)
    pause = threading.Event()
    while not condition():
        assert datetime.now(UTC) < deadline, "condition not reached in time"
        pause.wait(0.02)


def test_an_idle_socket_is_closed(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    def short_idle(websocket: WebSocket) -> ChatSocketDeps:
        deps = get_chat_socket_deps(websocket)
        return replace(
            deps, limits=SocketLimits(max_sockets_per_user=5, idle_close=timedelta(seconds=1))
        )

    integration_client.app.dependency_overrides[get_chat_socket_deps] = short_idle
    try:
        with _connect(integration_client, user) as socket:
            _ready(receiver, socket, user.id)
            assert _close_code(receiver, socket) == 1000
    finally:
        integration_client.app.dependency_overrides.clear()


def test_a_token_behind_a_status_change_is_closed_with_4401_on_its_next_frame(
    integration_client: TestClient,
    integration_settings: Any,
    receiver: ThreadPoolExecutor,
    sync_redis: SyncRedis,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    with _connect(integration_client, user) as socket:
        _ready(receiver, socket, user.id)
        set_user_role_and_status(
            integration_client, user.id, role=UserRole.USER, status=UserStatus.SUSPENDED
        )
        # Only this user's cached account summary is dropped (the shared test Redis keeps the
        # rest), as the users after-commit write of the new version would.
        sync_redis.delete(f"auth:account:{user.id}:1")
        socket.send_json({"type": "ping"})
        # The status change bumps the authorization version: the token is refused (4401) and the
        # client refreshes; the restricted token it gets then is refused on connect (4403).
        assert _close_code(receiver, socket) == 4401


def test_frames_are_never_logged_with_text_or_token(
    integration_client: TestClient,
    receiver: ThreadPoolExecutor,
    chat_world: tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID],
    caplog: pytest.LogCaptureFixture,
) -> None:
    organizer, _, _, chat_id = chat_world
    secret_text = "the code word is " + uuid4().hex

    with _connect(integration_client, organizer) as socket:
        _ready(receiver, socket, organizer.id)
        socket.send_json(
            {
                "type": "send_message",
                "request_id": str(uuid4()),
                "chat_id": str(chat_id),
                "client_message_id": str(uuid4()),
                "text": secret_text,
            }
        )
        _receive_until(receiver, socket, "message_ack")
        socket.send_text(json.dumps({"type": "send_message", "text": secret_text}))
        _receive_until(receiver, socket, "error")

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert secret_text not in logged
    assert organizer.access_token not in logged
