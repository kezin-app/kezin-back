import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.common.authorization.entities import CachedSessionState
from app.common.authorization.redis_store import (
    RedisAccessStateStore,
    account_summary_key,
    session_state_key,
    user_version_key,
)
from app.common.contracts.accounts import AccountSummary
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError

pytestmark = pytest.mark.integration


def _summary(user_id: Any, version: int) -> AccountSummary:
    return AccountSummary(
        user_id=user_id,
        role="user",
        status="suspended",
        status_until=datetime(2026, 12, 31, 18, 0, tzinfo=UTC),
        status_reason_code="spam",
        appeal_decision_id=uuid4(),
        deletion_due_on=None,
        authorization_version=version,
    )


def _run(integration_settings: Any, scenario: Any) -> None:
    async def runner() -> None:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        try:
            await redis.flushdb()
            await scenario(redis, RedisAccessStateStore(redis, ttl_seconds=60))
        finally:
            await redis.flushdb()
            await redis.aclose()

    asyncio.run(runner())


def test_authorization_version_never_moves_backwards(integration_settings: Any) -> None:
    async def scenario(redis: Redis, store: RedisAccessStateStore) -> None:
        user_id = uuid4()
        await store.set_authorization_version(user_id, 5)
        await store.set_authorization_version(user_id, 3)

        state = await store.get(user_id, uuid4(), 5)

        assert state.current_version == 5
        assert state.session is None
        assert state.account is None

    _run(integration_settings, scenario)


def test_session_and_account_round_trip_with_the_cache_ttl(integration_settings: Any) -> None:
    async def scenario(redis: Redis, store: RedisAccessStateStore) -> None:
        user_id, session_id = uuid4(), uuid4()
        session = CachedSessionState(user_id, "app", datetime.now(UTC) + timedelta(days=1), False)
        summary = _summary(user_id, 4)

        await store.cache_session(session_id, session)
        await store.cache_account(summary)
        state = await store.get(user_id, session_id, 4)

        assert state.session == session
        assert state.account == summary
        assert state.current_version == 4
        assert 0 < await redis.ttl(session_state_key(session_id)) <= 60
        assert 0 < await redis.ttl(account_summary_key(user_id, 4)) <= 60
        assert (await store.get(user_id, session_id, 3)).account is None

        await store.forget_sessions([session_id])
        assert (await store.get(user_id, session_id, 4)).session is None

    _run(integration_settings, scenario)


@pytest.mark.parametrize("key_kind", ["version", "session", "account"])
def test_malformed_entry_is_a_dependency_failure(integration_settings: Any, key_kind: str) -> None:
    async def scenario(redis: Redis, store: RedisAccessStateStore) -> None:
        user_id, session_id = uuid4(), uuid4()
        key = {
            "version": user_version_key(user_id),
            "session": session_state_key(session_id),
            "account": account_summary_key(user_id, 1),
        }[key_kind]
        await redis.set(key, b"{not json")

        with pytest.raises(InvalidDependencyStateError):
            await store.get(user_id, session_id, 1)

    _run(integration_settings, scenario)


def test_unreachable_redis_is_dependency_unavailable() -> None:
    async def scenario() -> None:
        redis = Redis(host="127.0.0.1", port=9, socket_connect_timeout=0.2)
        store = RedisAccessStateStore(redis, ttl_seconds=60)
        try:
            with pytest.raises(DependencyUnavailableError):
                await store.get(uuid4(), uuid4(), 1)
        finally:
            await redis.aclose()

    asyncio.run(scenario())


def test_forget_keeps_a_revocation_that_lands_after_the_refresh(
    integration_settings: Any,
) -> None:
    async def scenario(redis: Redis, store: RedisAccessStateStore) -> None:
        user_id, revoked_id, active_id = uuid4(), uuid4(), uuid4()
        active = CachedSessionState(user_id, "app", datetime.now(UTC) + timedelta(days=1), False)
        await store.cache_session(active_id, active)
        # A revocation blocked behind the refresh writes its tombstone first; the refresh's
        # post-commit forget then runs on both keys.
        await store.mark_sessions_revoked([revoked_id])

        await store.forget_sessions([revoked_id, active_id, uuid4()])
        await store.cache_session(revoked_id, active)

        revoked = await store.get(user_id, revoked_id, 1)
        assert revoked.session_revoked is True
        assert revoked.session is None
        assert await redis.exists(session_state_key(active_id)) == 0

    _run(integration_settings, scenario)


def test_revocation_tombstone_blocks_a_later_read_through_write(integration_settings: Any) -> None:
    async def scenario(redis: Redis, store: RedisAccessStateStore) -> None:
        user_id, session_id = uuid4(), uuid4()
        active = CachedSessionState(user_id, "app", datetime.now(UTC) + timedelta(days=1), False)
        await store.cache_session(session_id, active)

        await store.mark_sessions_revoked([session_id])
        # A request that read the row before the revocation caches it afterwards.
        await store.cache_session(session_id, active)

        state = await store.get(user_id, session_id, 1)
        assert state.session_revoked is True
        assert state.session is None
        assert 0 < await redis.ttl(session_state_key(session_id)) <= 60

    _run(integration_settings, scenario)


def test_read_through_write_does_not_replace_a_cached_state(integration_settings: Any) -> None:
    async def scenario(redis: Redis, store: RedisAccessStateStore) -> None:
        user_id, session_id = uuid4(), uuid4()
        expires_at = datetime.now(UTC) + timedelta(days=1)
        first = CachedSessionState(user_id, "app", expires_at, False)
        await store.cache_session(session_id, first)
        await store.cache_session(session_id, CachedSessionState(user_id, "app", expires_at, True))

        assert (await store.get(user_id, session_id, 1)).session == first

    _run(integration_settings, scenario)
