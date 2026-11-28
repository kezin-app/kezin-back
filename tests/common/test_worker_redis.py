"""The worker's own Redis client and the access-state store over it (`app/core/redis.py`)."""

import asyncio
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.common.authorization.redis_store import user_version_key
from app.core import redis as worker_redis
from app.core.config import get_settings
from app.core.dependencies import build_module_jobs, get_worker_access_state_store
from app.core.redis import WorkerAccessStateStore, close_worker_redis, get_worker_redis


class RedisStub:
    def __init__(self, url: str) -> None:
        self.url = url
        self.closed = False
        self.evals: list[tuple[Any, ...]] = []
        self.options: dict[str, Any] = {}

    async def eval(self, _script: str, _keys: int, *arguments: Any) -> Any:
        self.evals.append(arguments)
        return arguments[-1]

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture()
def opened(monkeypatch: pytest.MonkeyPatch) -> list[RedisStub]:
    clients: list[RedisStub] = []

    def from_url(url: str, **_options: Any) -> RedisStub:
        clients.append(RedisStub(url))
        clients[-1].options = _options
        return clients[-1]

    monkeypatch.setattr(worker_redis.Redis, "from_url", from_url)
    monkeypatch.setattr(worker_redis, "_worker_redis", None)
    return clients


def test_the_worker_client_is_opened_once_on_first_use(opened: list[RedisStub]) -> None:
    assert opened == []

    first = get_worker_redis()
    second = get_worker_redis()

    assert first is second
    assert [client.url for client in opened] == [get_settings().redis_url]


def test_closing_closes_the_client_and_a_later_use_opens_a_new_one(
    opened: list[RedisStub],
) -> None:
    get_worker_redis()

    asyncio.run(close_worker_redis())
    asyncio.run(close_worker_redis())
    get_worker_redis()

    assert [client.closed for client in opened] == [True, False]


def test_closing_without_a_client_opens_none(opened: list[RedisStub]) -> None:
    asyncio.run(close_worker_redis())

    assert opened == []


def test_the_store_connects_only_when_used_and_follows_a_reopened_client(
    opened: list[RedisStub],
) -> None:
    store = WorkerAccessStateStore()
    user_id = uuid4()
    assert opened == []

    asyncio.run(store.set_authorization_version(user_id, 3))
    asyncio.run(close_worker_redis())
    asyncio.run(store.set_authorization_version(user_id, 4))

    assert [client.evals for client in opened] == [
        [(user_version_key(user_id), "3")],
        [(user_version_key(user_id), "4")],
    ]


def test_building_the_jobs_opens_no_redis_client(opened: list[RedisStub]) -> None:
    build_module_jobs()

    assert isinstance(get_worker_access_state_store(), WorkerAccessStateStore)
    assert opened == []


def test_the_worker_client_has_socket_timeouts(opened: list[RedisStub]) -> None:
    get_worker_redis()

    assert opened[0].options["socket_timeout"] == worker_redis.WORKER_REDIS_TIMEOUT_SECONDS
    assert opened[0].options["socket_connect_timeout"] == worker_redis.WORKER_REDIS_TIMEOUT_SECONDS
    assert 0 < worker_redis.WORKER_REDIS_TIMEOUT_SECONDS <= 10


@pytest.mark.parametrize("failing", [None, "close_async", "dispose"])
def test_leaving_the_worker_runtime_closes_the_client(
    opened: list[RedisStub], monkeypatch: pytest.MonkeyPatch, failing: str | None
) -> None:
    from app.worker import build_runtime

    runtime = build_runtime(get_settings())

    async def close_async() -> None:
        if failing == "close_async":
            raise ConnectionError("synthetic queue failure")

    async def dispose() -> None:
        if failing == "dispose":
            raise ConnectionError("synthetic engine failure")

    monkeypatch.setattr(runtime.job_app, "close_async", close_async)
    monkeypatch.setattr(runtime, "_engine", SimpleNamespace(dispose=dispose))
    get_worker_redis()

    async def leave() -> None:
        await runtime.__aexit__(None, None, None)

    if failing is None:
        asyncio.run(leave())
    else:
        with pytest.raises(ConnectionError):
            asyncio.run(leave())

    assert [client.closed for client in opened] == [True]
