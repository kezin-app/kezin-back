from collections.abc import Iterable
from uuid import UUID

from fastapi import Request
from redis.asyncio import Redis

from app.common.authorization.entities import CachedAccessState, CachedSessionState
from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.accounts import AccountSummary
from app.core.config import get_settings


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


# The worker has no `app.state`: its jobs and subscribers share one client of their own. It is
# created on first use, connects on its first command, and is closed with the worker
# (`WorkerRuntime.__aexit__`). A later use opens a new client, so one process may run several
# worker runtimes one after another (the integration tests do).
# A job never waits on Redis longer than this: the write it guards is logged and skipped.
WORKER_REDIS_TIMEOUT_SECONDS = 5.0
_worker_redis: Redis | None = None


def get_worker_redis() -> Redis:
    global _worker_redis
    if _worker_redis is None:
        _worker_redis = Redis.from_url(
            get_settings().redis_url,
            decode_responses=False,
            socket_timeout=WORKER_REDIS_TIMEOUT_SECONDS,
            socket_connect_timeout=WORKER_REDIS_TIMEOUT_SECONDS,
        )
    return _worker_redis


async def close_worker_redis() -> None:
    global _worker_redis
    redis, _worker_redis = _worker_redis, None
    if redis is not None:
        await redis.aclose()


class WorkerAccessStateStore(AccessStateStore):
    """The access-state cache for jobs and subscribers, over the worker's Redis client.

    It resolves the client on every call, so it can be built before the worker starts and
    stays valid after a worker runtime closed its client.
    """

    def _store(self) -> RedisAccessStateStore:
        return RedisAccessStateStore(
            get_worker_redis(), ttl_seconds=get_settings().auth_access_state_cache_ttl_seconds
        )

    async def get(
        self, user_id: UUID, session_id: UUID, authorization_version: int
    ) -> CachedAccessState:
        return await self._store().get(user_id, session_id, authorization_version)

    async def cache_session(self, session_id: UUID, state: CachedSessionState) -> None:
        await self._store().cache_session(session_id, state)

    async def cache_account(self, summary: AccountSummary) -> None:
        await self._store().cache_account(summary)

    async def set_authorization_version(self, user_id: UUID, version: int) -> None:
        await self._store().set_authorization_version(user_id, version)

    async def mark_sessions_revoked(self, session_ids: Iterable[UUID]) -> None:
        await self._store().mark_sessions_revoked(session_ids)

    async def forget_sessions(self, session_ids: Iterable[UUID]) -> None:
        await self._store().forget_sessions(session_ids)
