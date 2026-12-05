"""The socket registry of `RedisChatRealtimeStore` and `RedisChatSocketHub` on the real Redis
(story 19-8; chats.md §2 "Realtime presence"; AD-13). Delivery is awaited with a timeout."""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.domain.interfaces.stores import RealtimeFrame
from app.modules.chats.infrastructure.integrations.redis_chat_socket_hub import (
    RedisChatSocketHub,
)
from app.modules.chats.infrastructure.redis.redis_chat_realtime_store import (
    RedisChatRealtimeStore,
)

pytestmark = pytest.mark.integration

TIMEOUT_SECONDS = 5.0


class _Listener:
    def __init__(self) -> None:
        self.frames: asyncio.Queue[Mapping[str, Any]] = asyncio.Queue()
        self.closed: asyncio.Queue[int] = asyncio.Queue()

    def deliver(self, frame: Mapping[str, Any]) -> None:
        self.frames.put_nowait(frame)

    def close(self, code: int) -> None:
        self.closed.put_nowait(code)

    async def next_frame(self) -> Mapping[str, Any]:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            return await self.frames.get()


async def _kill_own_pattern_subscribers(redis: Redis) -> None:
    """Drop the hub's subscription only: the shared test Redis also serves other worktrees, so
    only pattern subscribers on this test's database index are killed."""
    database = redis.connection_pool.connection_kwargs.get("db", 0)
    clients = await redis.client_list(_type="pubsub")
    killed = 0
    for client in clients:
        if int(client.get("db", -1)) == int(database) and int(client.get("psub", 0)) > 0:
            await redis.client_kill_filter(_id=client["id"])
            killed += 1
    assert killed == 1


def test_the_registry_limits_live_sockets_and_drops_lapsed_ones(integration_settings: Any) -> None:
    user_id, chat_id = uuid4(), uuid4()
    now = datetime.now(UTC)
    live_until = now + timedelta(seconds=90)

    async def scenario() -> None:
        redis = Redis.from_url(integration_settings.redis_url)
        store = RedisChatRealtimeStore(redis)
        try:
            first, second, third = uuid4(), uuid4(), uuid4()
            for connection_id in (first, second):
                assert await store.register_socket(
                    user_id, connection_id, now=now, live_until=live_until, limit=2
                )
            assert not await store.register_socket(
                user_id, third, now=now, live_until=live_until, limit=2
            )
            assert await store.register_socket(
                user_id, first, now=now, live_until=live_until, limit=2
            )
            assert 0 < await redis.pttl(f"chats:sockets:{user_id}") <= 90_000
            assert await store.list_connected_user_ids([user_id]) == frozenset({user_id})

            later = now + timedelta(seconds=91)
            assert await store.register_socket(
                user_id, third, now=later, live_until=later + timedelta(seconds=90), limit=2
            )
            assert await redis.zcard(f"chats:sockets:{user_id}") == 1

            await store.refresh_socket(
                user_id, third, [chat_id], now=later, live_until=later + timedelta(seconds=90)
            )
            assert await store.list_present_user_ids(chat_id, [user_id], now=later) == {user_id}
            await store.remove_presence(chat_id, user_id, third)
            assert await store.list_present_user_ids(chat_id, [user_id], now=later) == frozenset()

            await store.refresh_socket(
                user_id, third, [chat_id], now=later, live_until=later + timedelta(seconds=90)
            )
            await store.unregister_socket(user_id, third, [chat_id])
            assert await redis.zcard(f"chats:sockets:{user_id}") == 0
            assert await redis.zcard(f"chats:presence:{chat_id}") == 0
        finally:
            await redis.aclose()

    asyncio.run(scenario())


def test_remove_user_presence_drops_every_socket_of_the_user_and_only_theirs(
    integration_settings: Any,
) -> None:
    user_id, other_id, chat_id, other_chat = uuid4(), uuid4(), uuid4(), uuid4()
    now = datetime.now(UTC)
    live_until = now + timedelta(seconds=90)

    async def scenario() -> None:
        redis = Redis.from_url(integration_settings.redis_url)
        store = RedisChatRealtimeStore(redis)
        try:
            first, second, others = uuid4(), uuid4(), uuid4()
            for user, connection in ((user_id, first), (user_id, second), (other_id, others)):
                await store.refresh_socket(
                    user, connection, [chat_id, other_chat], now=now, live_until=live_until
                )

            await store.remove_user_presence(chat_id, user_id)
            await store.remove_user_presence(uuid4(), user_id)

            assert await store.list_present_user_ids(
                chat_id, [user_id, other_id], now=now
            ) == frozenset({other_id})
            assert await store.list_present_user_ids(other_chat, [user_id], now=now) == frozenset(
                {user_id}
            )
        finally:
            await redis.delete(f"chats:presence:{chat_id}", f"chats:presence:{other_chat}")
            await redis.delete(f"chats:sockets:{user_id}", f"chats:sockets:{other_id}")
            await redis.aclose()

    asyncio.run(scenario())


def test_the_registry_reports_an_unreachable_redis() -> None:
    async def scenario() -> None:
        redis = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
        store = RedisChatRealtimeStore(redis)
        now = datetime.now(UTC)
        try:
            with pytest.raises(DependencyUnavailableError):
                await store.register_socket(
                    uuid4(), uuid4(), now=now, live_until=now + timedelta(seconds=1), limit=5
                )
        finally:
            await redis.aclose()

    asyncio.run(scenario())


def test_the_hub_delivers_published_frames_to_the_users_listeners_only(
    integration_settings: Any,
) -> None:
    alice, bob = uuid4(), uuid4()

    async def scenario() -> None:
        redis = Redis.from_url(integration_settings.redis_url)
        hub = RedisChatSocketHub(redis)
        store = RedisChatRealtimeStore(redis)
        alice_phone, alice_tablet, bob_phone = _Listener(), _Listener(), _Listener()
        try:
            await hub.attach(alice, alice_phone)
            await hub.attach(alice, alice_tablet)
            await hub.attach(bob, bob_phone)
            frame = {"type": "unread_changed", "chat_id": str(uuid4()), "unread_count": 2}

            await store.publish([RealtimeFrame(alice, frame)])

            assert await alice_phone.next_frame() == frame
            assert await alice_tablet.next_frame() == frame
            hub.detach(alice, alice_tablet)
            await store.publish([RealtimeFrame(bob, {"type": "pong"})])
            assert await bob_phone.next_frame() == {"type": "pong"}
            assert alice_phone.frames.empty() and alice_tablet.frames.empty()
            assert hub.socket_count == 2
        finally:
            await hub.aclose()
            await redis.aclose()

    asyncio.run(scenario())


def test_the_hub_closes_its_sockets_when_the_subscription_fails(
    integration_settings: Any,
) -> None:
    user_id: UUID = uuid4()

    async def scenario() -> None:
        redis = Redis.from_url(integration_settings.redis_url)
        hub = RedisChatSocketHub(redis)
        listener = _Listener()
        try:
            await hub.attach(user_id, listener)
            await _kill_own_pattern_subscribers(redis)
            async with asyncio.timeout(TIMEOUT_SECONDS):
                assert await listener.closed.get() == 1011
        finally:
            await hub.aclose()
            await redis.aclose()

    asyncio.run(scenario())


def test_the_hub_refuses_a_listener_when_redis_is_unreachable() -> None:
    async def scenario() -> None:
        redis = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
        hub = RedisChatSocketHub(redis, subscribe_timeout_seconds=1.0)
        listener = _Listener()
        try:
            with pytest.raises(DependencyUnavailableError):
                await hub.attach(uuid4(), listener)
            assert hub.socket_count == 0
        finally:
            await hub.aclose()
            await redis.aclose()

    asyncio.run(scenario())
