"""Helpers of the chat socket integration tests (stories 19-8, 19-9): a real app socket through
the TestClient, frames received with a timeout (never a sleep), and seeded chats and members."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis as SyncRedis
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.modules.chats.infrastructure.persistence.sqlalchemy_models import ChatModel
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from tests.factories.events import seed_event
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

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


def receive(executor: ThreadPoolExecutor, socket: WebSocketTestSession) -> dict[str, Any]:
    """The next frame, or a failure after the timeout; a close raises `WebSocketDisconnect`."""
    return executor.submit(socket.receive_json).result(timeout=RECEIVE_TIMEOUT_SECONDS)


def close_code(executor: ThreadPoolExecutor, socket: WebSocketTestSession) -> int:
    with pytest.raises(WebSocketDisconnect) as closed:
        receive(executor, socket)
    return closed.value.code


def receive_until(
    executor: ThreadPoolExecutor, socket: WebSocketTestSession, frame_type: str
) -> list[dict[str, Any]]:
    """Frames up to and including the first of `frame_type`."""
    frames = [receive(executor, socket)]
    while frames[-1]["type"] != frame_type:
        frames.append(receive(executor, socket))
    return frames


def seed_chat(organizer_id: UUID) -> tuple[UUID, UUID]:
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


def seed_going(event_id: UUID, user_id: UUID) -> UUID:
    """A going participation of the user; its id."""

    async def operation(session: Any) -> UUID:
        participation = ParticipationModel(
            event_id=event_id,
            user_id=user_id,
            status="going",
            join_path="open",
            joined_at=BASE,
            created_at=BASE,
        )
        session.add(participation)
        await session.commit()
        return participation.id

    return run_db_operation(operation)


def connect(client: TestClient, user: AuthenticatedUser | None = None, token: str | None = None):
    headers = auth_headers(token or user.access_token) if (user or token) else {}
    return client.websocket_connect(WS_PATH, headers=headers)


def ready(executor: ThreadPoolExecutor, socket: WebSocketTestSession, user_id: UUID) -> None:
    frame = receive(executor, socket)
    assert frame["type"] == "ready"
    assert frame["user_id"] == str(user_id)
    datetime.fromisoformat(frame["server_time"])


def subscribe(
    executor: ThreadPoolExecutor, socket: WebSocketTestSession, chat_id: UUID
) -> dict[str, Any]:
    request_id = uuid4()
    socket.send_json({"type": "subscribe", "request_id": str(request_id), "chat_id": str(chat_id)})
    frame = receive(executor, socket)
    assert frame["request_id"] == str(request_id)
    return frame


@pytest.fixture
def chat_world(
    integration_client: TestClient, integration_settings: Any
) -> tuple[AuthenticatedUser, AuthenticatedUser, UUID, UUID]:
    organizer = create_authenticated_user(integration_client, integration_settings)
    member = create_authenticated_user(integration_client, integration_settings)
    event_id, chat_id = seed_chat(organizer.id)
    seed_going(event_id, member.id)
    return organizer, member, event_id, chat_id
