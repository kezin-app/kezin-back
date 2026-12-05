"""How one chat socket filters what the hub hands over (story 19-8; Decision D-CHT-42)."""

import asyncio
from typing import Any, cast
from uuid import UUID, uuid4

from app.modules.chats.api.router import _ChatSocket, _Close


def _socket() -> _ChatSocket:
    return _ChatSocket(cast(Any, None), cast(Any, None), None)


def _queued(socket: _ChatSocket) -> list[Any]:
    outbox = socket._outbox
    items = []
    while not outbox.empty():
        items.append(outbox.get_nowait())
    return items


def _chat_frame(frame_type: str, chat_id: UUID) -> dict[str, Any]:
    return {"type": frame_type, "chat_id": str(chat_id)}


def test_chat_frames_reach_only_a_subscribed_socket_and_unread_changed_always() -> None:
    async def scenario() -> None:
        socket, subscribed, other = _socket(), uuid4(), uuid4()
        socket._subscribed.add(subscribed)

        socket.deliver(_chat_frame("message_created", subscribed))
        socket.deliver(_chat_frame("message_created", other))
        socket.deliver(_chat_frame("unread_changed", other))
        socket.deliver({"type": "surprise"})

        assert [item["type"] for item in _queued(socket)] == ["message_created", "unread_changed"]

    asyncio.run(scenario())


def test_membership_revoked_ends_the_subscription() -> None:
    async def scenario() -> None:
        socket, chat_id = _socket(), uuid4()
        socket._subscribed.add(chat_id)

        socket.deliver(_chat_frame("membership_revoked", chat_id))
        socket.deliver(_chat_frame("message_created", chat_id))

        assert [item["type"] for item in _queued(socket)] == ["membership_revoked"]
        assert chat_id not in socket._subscribed

    asyncio.run(scenario())


def test_an_answer_reaches_only_the_asking_socket_once() -> None:
    async def scenario() -> None:
        socket, request_id = _socket(), uuid4()
        answer = {"type": "read_marker_updated", "request_id": str(request_id), "marker": {}}

        socket.deliver(answer)
        socket._awaiting.add(request_id)
        socket.deliver(answer)
        socket.deliver(answer)

        assert _queued(socket) == [answer]
        assert socket._awaiting == set()

    asyncio.run(scenario())


def test_a_full_backlog_closes_the_socket_with_1013() -> None:
    async def scenario() -> None:
        socket = _socket()
        for _ in range(300):
            socket.deliver({"type": "unread_changed"})

        assert _queued(socket) == [_Close(1013)]

    asyncio.run(scenario())


def test_an_internal_socket_close_closes_after_the_queued_frames_and_never_reaches_the_client() -> (
    None
):
    async def scenario() -> None:
        socket = _socket()

        socket.deliver({"type": "unread_changed"})
        socket.deliver({"type": "socket_close", "code": 4403})
        socket.deliver({"type": "unread_changed"})
        socket.deliver({"type": "socket_close", "code": 1000})

        assert _queued(socket) == [{"type": "unread_changed"}, _Close(4403)]

    asyncio.run(scenario())
