"""`chats.close_chats` on PostgreSQL and Redis (story 19-7; BRQ-09 R3, A3, AC5; AD-5, AD-13):
the repository statement, and the job through the real worker with the real participations
reader. No job-run count is asserted: the real worker also runs periodic ticks (epic 3 retro P5).
"""

import asyncio
import functools
import json
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis import Redis as SyncRedis
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.core.dependencies import build_event_registry, event_membership_reader_for
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.chats.application.jobs import CLOSE_CHATS_JOB_NAME, close_chats_job
from app.modules.chats.application.mappers.chat_message_mapper import utc_text
from app.modules.chats.application.use_cases.update_chat_end import UpdateChatEndUseCase
from app.modules.chats.domain.enums import ChatState
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import ChatModel
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from app.modules.chats.infrastructure.redis.redis_chat_realtime_store import (
    RedisChatRealtimeStore,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
BASE = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _seed_chat(maker: SessionMaker, read_only_at: datetime, **values: Any) -> ChatModel:
    chat = ChatModel(
        event_id=uuid4(),
        organizer_id=uuid4(),
        event_end_at=read_only_at - timedelta(days=7),
        read_only_at=read_only_at,
        **values,
    )
    async with maker() as session:
        session.add(chat)
        await session.commit()
        await session.refresh(chat)
    return chat


async def _seed_going(maker: SessionMaker, event_id: UUID, user_id: UUID) -> None:
    async with maker() as session:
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


async def _chat(maker: SessionMaker, chat_id: UUID) -> ChatModel:
    async with maker() as session:
        chat = await session.get(ChatModel, chat_id)
    assert chat is not None
    return chat


async def _read_only_events(maker: SessionMaker, chat_id: UUID) -> list[dict[str, Any]]:
    async with maker() as session:
        rows = await session.scalars(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "chats.chat.read_only",
                OutboxEventModel.aggregate_id == chat_id,
            )
        )
        return [dict(row) for row in rows]


# --- repository -----------------------------------------------------------------------------


@_async_test
async def test_close_due_chats_closes_due_open_chats_and_leaves_the_rest(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    now = utc_now()
    due = await _seed_chat(maker, now - timedelta(minutes=5))
    exactly_now = await _seed_chat(maker, now)
    later = await _seed_chat(maker, now + timedelta(minutes=5))
    frozen = await _seed_chat(
        maker, now - timedelta(minutes=5), state="read_only", frozen_at=BASE, read_only_since=BASE
    )

    async with maker() as session:
        closed = await SqlAlchemyChatRepository(session).close_due_chats(now, limit=1000)
        await session.commit()

    ids = {chat.id for chat in closed}
    assert {due.id, exactly_now.id} <= ids
    assert not {later.id, frozen.id} & ids
    stored = await _chat(maker, due.id)
    assert (stored.state, stored.read_only_since) == ("read_only", now)
    assert (await _chat(maker, later.id)).state == "open"
    assert (await _chat(maker, frozen.id)).read_only_since == BASE
    returned = next(chat for chat in closed if chat.id == due.id)
    assert (returned.state, returned.read_only_at) == (ChatState.READ_ONLY, due.read_only_at)


@_async_test
async def test_close_due_chats_takes_the_oldest_first_up_to_the_limit(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    # Older than any chat another test leaves open, so these two are the oldest due.
    oldest = await _seed_chat(maker, datetime(2000, 1, 1, tzinfo=UTC))
    second = await _seed_chat(maker, datetime(2000, 1, 2, tzinfo=UTC))

    async with maker() as session:
        closed = await SqlAlchemyChatRepository(session).close_due_chats(utc_now(), limit=1)
        await session.commit()

    assert [chat.id for chat in closed] == [oldest.id]
    assert (await _chat(maker, second.id)).state == "open"


@_async_test
async def test_a_chat_locked_while_its_time_moves_later_is_skipped_and_stays_open(
    integration_session_maker: SessionMaker,
) -> None:
    """The fire-time re-read: a lifecycle reaction holds the row and moves `read_only_at` later
    while the job runs; the job does not wait for it and never closes the chat."""
    maker = integration_session_maker
    now = utc_now()
    chat = await _seed_chat(maker, now - timedelta(minutes=1))

    async with maker() as mover:
        moved = await UpdateChatEndUseCase(
            SqlAlchemyChatRepository(mover), clock=lambda: now
        ).execute(chat.event_id, now + timedelta(days=1))
        assert moved is True  # the row is locked and changed, not committed yet
        async with maker() as job:
            closed = await SqlAlchemyChatRepository(job).close_due_chats(now, limit=1000)
            await job.commit()
        await mover.commit()

    assert chat.id not in {item.id for item in closed}
    stored = await _chat(maker, chat.id)
    assert (stored.state, stored.read_only_at) == ("open", now + timedelta(days=8))

    async with maker() as session:
        again = await SqlAlchemyChatRepository(session).close_due_chats(now, limit=1000)
        await session.commit()
    assert chat.id not in {item.id for item in again}


# --- the job through the real worker --------------------------------------------------------


def _listen(redis: SyncRedis, user_id: UUID) -> Any:
    pubsub = redis.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(f"chats:user:{user_id}")
    assert pubsub.get_message(timeout=1.0) is None  # the subscription is active
    return pubsub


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


class _Worker:
    def __init__(self, settings: Any, redis: Redis) -> None:
        events = build_event_registry()
        self.harness = OutboxHarness(
            settings,
            events=events,
            jobs=(
                close_chats_job(
                    chats_for=SqlAlchemyChatRepository,
                    memberships_for=event_membership_reader_for,
                    outbox_for=lambda session: OutboxStore(session, events),
                    realtime_for=lambda: RedisChatRealtimeStore(redis),
                ),
            ),
        )


@_async_test
async def test_the_job_closes_the_chat_emits_read_only_and_tells_connected_members(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    maker = integration_session_maker
    chat = await _seed_chat(maker, utc_now() - timedelta(minutes=1))
    online, offline = uuid4(), uuid4()
    await _seed_going(maker, chat.event_id, online)
    await _seed_going(maker, chat.event_id, offline)
    sync_redis = SyncRedis.from_url(integration_settings.redis_url)
    redis = Redis.from_url(integration_settings.redis_url)
    try:
        sync_redis.sadd(f"chats:sockets:{online}", "connection-1")
        online_frames, offline_frames = _listen(sync_redis, online), _listen(sync_redis, offline)
        worker = _Worker(integration_settings, redis)
        async with worker.harness:
            await worker.harness.request_job(CLOSE_CHATS_JOB_NAME)
            await worker.harness.run_until_idle()

        stored = await _chat(maker, chat.id)
        assert stored.state == "read_only"
        assert stored.read_only_since is not None
        assert await _read_only_events(maker, chat.id) == [
            {
                "chat_id": str(chat.id),
                "event_id": str(chat.event_id),
                "read_only_at": chat.read_only_at.isoformat(),
            }
        ]
        assert _frames(online_frames) == [
            {
                "type": "chat_state_changed",
                "chat_id": str(chat.id),
                "state": "read_only",
                "read_only_at": utc_text(chat.read_only_at),
            },
            {
                "type": "unread_changed",
                "chat_id": str(chat.id),
                "event_id": str(chat.event_id),
                "unread_count": 0,
            },
        ]
        assert _frames(offline_frames) == []
    finally:
        sync_redis.delete(f"chats:sockets:{online}")
        sync_redis.close()
        await redis.aclose()


@_async_test
async def test_a_chat_whose_time_moved_later_after_the_job_was_requested_stays_open(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    maker = integration_session_maker
    now = utc_now()
    chat = await _seed_chat(maker, now - timedelta(minutes=1))
    redis = Redis.from_url(integration_settings.redis_url)
    try:
        worker = _Worker(integration_settings, redis)
        async with worker.harness:
            await worker.harness.request_job(CLOSE_CHATS_JOB_NAME)
            # The event end moves later between the request and the run (events.event.changed).
            async with maker() as session:
                await UpdateChatEndUseCase(SqlAlchemyChatRepository(session)).execute(
                    chat.event_id, now + timedelta(days=1)
                )
                await session.commit()
            await worker.harness.run_until_idle()
    finally:
        await redis.aclose()

    stored = await _chat(maker, chat.id)
    assert (stored.state, stored.read_only_since) == ("open", None)
    assert stored.read_only_at == now + timedelta(days=8)
    assert await _read_only_events(maker, chat.id) == []
