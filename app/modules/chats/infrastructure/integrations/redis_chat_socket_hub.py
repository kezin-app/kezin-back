"""The per-process socket hub of `/v1/chats/ws` (chats-design "WebSocket"; AD-13; Decision
D-CHT-41).

One Redis pattern subscription (`chats:user:*`) per process delivers what the use cases, jobs and
subscribers publish through `ChatRealtimeStore.publish` to the sockets of that user open in this
process. When the subscription fails, every local socket is closed with 1011, so the clients
reconnect and catch up from history; the subscription is then retried with a backoff. Frames are
never logged.
"""

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from redis.asyncio import Redis
from redis.asyncio.client import PubSub
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.domain.interfaces.integrations import ChatSocketListener

logger = logging.getLogger(__name__)

_PATTERN: Final = "chats:user:*"
_CHANNEL_PREFIX: Final = "chats:user:"
_DEPENDENCY: Final = "redis"
_CLOSE_SERVER_ERROR: Final = 1011
_FIRST_BACKOFF_SECONDS: Final = 0.5
_MAX_BACKOFF_SECONDS: Final = 30.0


def _text(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


class RedisChatSocketHub:
    def __init__(self, redis: Redis, *, subscribe_timeout_seconds: float = 5.0) -> None:
        self._redis = redis
        self._subscribe_timeout = subscribe_timeout_seconds
        self._listeners: dict[UUID, set[ChatSocketListener]] = {}
        self._subscribed = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._closed = False

    async def attach(self, user_id: UUID, listener: ChatSocketListener) -> None:
        if self._closed:
            raise DependencyUnavailableError(_DEPENDENCY)
        self._listeners.setdefault(user_id, set()).add(listener)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._listen(), name="chats-socket-hub")
        try:
            async with asyncio.timeout(self._subscribe_timeout):
                await self._subscribed.wait()
        except TimeoutError as exc:
            self.detach(user_id, listener)
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    def detach(self, user_id: UUID, listener: ChatSocketListener) -> None:
        listeners = self._listeners.get(user_id)
        if listeners is None:
            return
        listeners.discard(listener)
        if not listeners:
            del self._listeners[user_id]

    @property
    def socket_count(self) -> int:
        return sum(len(listeners) for listeners in self._listeners.values())

    async def aclose(self) -> None:
        self._closed = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _listen(self) -> None:
        backoff = _FIRST_BACKOFF_SECONDS
        while not self._closed:
            pubsub = self._redis.pubsub()
            try:
                await pubsub.psubscribe(_PATTERN)
                await self._read(pubsub)
            except RedisError, OSError:
                logger.warning("chat_socket_hub_listener_failed dependency=redis")
            finally:
                self._subscribed.clear()
                await self._close_pubsub(pubsub)
            self._close_all()
            if not self._listeners:
                return
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, _MAX_BACKOFF_SECONDS)

    async def _read(self, pubsub: PubSub) -> None:
        async for message in pubsub.listen():
            kind = _text(message.get("type"))
            if kind == "psubscribe":
                self._subscribed.set()
            elif kind == "pmessage":
                self._dispatch(_text(message.get("channel")), message.get("data"))

    def _dispatch(self, channel: str, data: Any) -> None:
        if not channel.startswith(_CHANNEL_PREFIX):
            return
        try:
            user_id = UUID(channel.removeprefix(_CHANNEL_PREFIX))
        except ValueError:
            return
        listeners = self._listeners.get(user_id)
        if not listeners:
            return
        try:
            frame = json.loads(data)
        except TypeError, ValueError:
            logger.warning("chat_socket_frame_unreadable user_id=%s", user_id)
            return
        if not isinstance(frame, Mapping):
            logger.warning("chat_socket_frame_unreadable user_id=%s", user_id)
            return
        for listener in tuple(listeners):
            listener.deliver(frame)

    def _close_all(self) -> None:
        for listeners in tuple(self._listeners.values()):
            for listener in tuple(listeners):
                listener.close(_CLOSE_SERVER_ERROR)

    @staticmethod
    async def _close_pubsub(pubsub: PubSub) -> None:
        try:
            await pubsub.aclose()
        except RedisError, OSError:
            logger.warning("chat_socket_hub_close_failed dependency=redis")
