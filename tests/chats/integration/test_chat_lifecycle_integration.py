"""The chat lifecycle over PostgreSQL through the real worker (chats.md §3, §6.2; BRQ-09 R1, R3,
A3, 4.6; BRQ-13 A6; AD-16 T1, T4-T8).

The events payloads follow `_events.md` (all fields) and go through the outbox JSON conversion;
`EventReader` is a full-Protocol double. The chat is keyed by the payload `event_id`, never by the
envelope `outbox_id`."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import utc_now
from app.common.events.subscriber import Subscriber
from app.core.dependencies import build_event_registry
from app.core.outbox.inbox import SqlAlchemyEventInbox
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.chats.application.dto import PublishedEvent
from app.modules.chats.application.subscribers import chat_lifecycle_subscribers
from app.modules.chats.application.use_cases.cancel_chat import CancelChatUseCase
from app.modules.chats.application.use_cases.create_or_resume_chat import (
    CreateOrResumeChatUseCase,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
    ChatReadMarkerModel,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from tests.chats.fakes import FakeEventReader, make_facts
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _base(event_id: UUID, organizer_id: UUID, at: datetime) -> dict[str, Any]:
    return {"event_id": event_id, "organizer_id": organizer_id, "type": "public", "occurred_at": at}


def published(
    event_id: UUID, organizer_id: UUID, end_at: datetime, *, is_resume: bool = False
) -> dict[str, Any]:
    at = utc_now()
    return {
        **_base(event_id, organizer_id, at),
        "title": "Board games",
        "category_id": uuid4(),
        "city_id": uuid4(),
        "start_at": end_at - timedelta(hours=3),
        "end_at": end_at,
        "capacity": 10,
        "published_at": at,
        "via": "restored" if is_resume else "direct",
        "is_resume": is_resume,
        "review_round": 0,
        "post_review_flagged": False,
    }


def changed(
    event_id: UUID, organizer_id: UUID, old_end: datetime, new_end: datetime
) -> dict[str, Any]:
    at = utc_now()
    times = {"start_at": new_end - timedelta(hours=3), "location_text": "Abay 1"}
    return {
        **_base(event_id, organizer_id, at),
        "changed_fields": ["end_at"],
        "old": {**times, "end_at": old_end, "meeting_point_text": None},
        "new": {**times, "end_at": new_end, "meeting_point_text": None},
        "schedule_or_place_changed": True,
        "capacity_old": 10,
        "capacity_new": 10,
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "changed_at": at,
    }


def hidden(event_id: UUID, organizer_id: UUID) -> dict[str, Any]:
    at = utc_now()
    return {
        **_base(event_id, organizer_id, at),
        "reason_kind": "moderator",
        "reason": "Hidden by a moderator.",
        "case_id": uuid4(),
        "action_id": uuid4(),
        "matched_stop_word_ids": [],
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "hidden_at": at,
    }


def unpublished(event_id: UUID, organizer_id: UUID, previous_state: str) -> dict[str, Any]:
    at = utc_now()
    return {
        **_base(event_id, organizer_id, at),
        "previous_state": previous_state,
        "reason": "Unpublished.",
        "actor_kind": "staff",
        "by_account_status": False,
        "case_id": None,
        "action_id": None,
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "unpublished_at": at,
    }


def cancelled(event_id: UUID, organizer_id: UUID, cancelled_at: datetime) -> dict[str, Any]:
    return {
        **_base(event_id, organizer_id, cancelled_at),
        "previous_state": "published",
        "reason_code": "organizer_cannot_attend",
        "reason_text": None,
        "cancelled_by": "organizer",
        "counted_in_reputation": True,
        "start_at": cancelled_at + timedelta(days=1),
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "cancelled_at": cancelled_at,
    }


def data_purged(event_id: UUID, organizer_id: UUID) -> dict[str, Any]:
    at = utc_now()
    return {**_base(event_id, organizer_id, at), "purged_at": at}


VERSIONS = {
    "events.event.published": 2,
    "events.event.changed": 2,
    "events.event.hidden": 2,
    "events.event.unpublished": 2,
    "events.event.cancelled": 2,
    "events.event.data_purged": 1,
}


class _Lifecycle:
    """A worker with the chats lifecycle subscribers and an `EventReader` double."""

    def __init__(self, settings: Any) -> None:
        self.events = FakeEventReader()
        self.registry = build_event_registry()
        registry = self.registry
        self.subscribers = chat_lifecycle_subscribers(
            SqlAlchemyChatRepository,
            lambda _session: self.events,
            lambda session: OutboxStore(session, registry),
        )
        self.harness = OutboxHarness(
            settings, events=registry, jobs=(), subscribers=self.subscribers
        )

    async def deliver(self, event_id: UUID, name: str, payload: dict[str, Any]) -> None:
        await self.harness.emit(event_id, name=name, version=VERSIONS[name], payload=payload)
        await self.harness.run_until_idle()

    def subscriber(self, event_name: str) -> Subscriber:
        return next(s for s in self.subscribers if s.event_name == event_name)


async def _chat(maker: SessionMaker, event_id: UUID) -> ChatModel:
    async with maker() as session:
        chat = await session.scalar(select(ChatModel).where(ChatModel.event_id == event_id))
    assert chat is not None
    return chat


async def _messages(maker: SessionMaker, chat_id: UUID) -> list[ChatMessageModel]:
    async with maker() as session:
        rows = await session.scalars(
            select(ChatMessageModel)
            .where(ChatMessageModel.chat_id == chat_id)
            .order_by(ChatMessageModel.created_at)
        )
        return list(rows)


async def _created_events(maker: SessionMaker, event_id: UUID) -> list[dict[str, Any]]:
    async with maker() as session:
        rows = await session.scalars(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "chats.chat.created",
                OutboxEventModel.payload["event_id"].astext == str(event_id),
            )
        )
        return [dict(row) for row in rows]


async def _execute(maker: SessionMaker, statement: Any) -> None:
    async with maker() as session:
        await session.execute(statement)
        await session.commit()


@_async_test
async def test_a_publication_creates_one_chat_and_redeliveries_change_nothing(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    lifecycle = _Lifecycle(integration_settings)
    event_id, organizer_id = uuid4(), uuid4()
    end_at = utc_now() + timedelta(days=2)
    payload = published(event_id, organizer_id, end_at)

    async with lifecycle.harness:
        await lifecycle.deliver(event_id, "events.event.published", payload)
        # A second publication of the same event (new envelope) and a resume never create.
        await lifecycle.deliver(event_id, "events.event.published", payload)
        await lifecycle.deliver(
            event_id,
            "events.event.published",
            published(event_id, organizer_id, end_at, is_resume=True),
        )

    chat = await _chat(integration_session_maker, event_id)
    assert chat.id != event_id
    assert (chat.state, chat.organizer_id) == ("open", organizer_id)
    assert chat.event_end_at == end_at
    assert chat.read_only_at == end_at + timedelta(days=7)
    created = await _created_events(integration_session_maker, event_id)
    assert created == [
        {"chat_id": str(chat.id), "event_id": str(event_id), "created_at": created[0]["created_at"]}
    ]


@_async_test
async def test_the_inbox_and_the_use_case_both_make_a_redelivered_cancellation_a_no_op(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    lifecycle = _Lifecycle(integration_settings)
    event_id, organizer_id = uuid4(), uuid4()
    cancelled_at = utc_now()

    async with lifecycle.harness:
        await lifecycle.deliver(
            event_id, "events.event.published", published(event_id, organizer_id, utc_now())
        )
        await lifecycle.deliver(
            event_id, "events.event.cancelled", cancelled(event_id, organizer_id, cancelled_at)
        )
        envelope = await lifecycle.harness.emit(
            event_id,
            name="events.event.cancelled",
            version=2,
            payload=cancelled(event_id, organizer_id, cancelled_at),
            commit=True,
        )
        subscriber = lifecycle.subscriber("events.event.cancelled")
        async with integration_session_maker() as session:
            assert await subscriber.deliver(envelope, session, SqlAlchemyEventInbox(session))
            await session.commit()
        async with integration_session_maker() as session:
            assert not await subscriber.deliver(envelope, session, SqlAlchemyEventInbox(session))
            await subscriber.handle(envelope, session)  # the effect itself is idempotent too
            await session.commit()
        await lifecycle.harness.run_until_idle()

    chat = await _chat(integration_session_maker, event_id)
    assert chat.cancelled_at == cancelled_at
    assert chat.read_only_at == cancelled_at + timedelta(hours=48)
    assert chat.state == "open"  # members may talk for 48 hours more (BRQ-09 A3)
    messages = await _messages(integration_session_maker, chat.id)
    assert [(m.kind, m.system_event, m.author_id, m.text) for m in messages] == [
        ("system", "event_cancelled", None, None)
    ]


@_async_test
async def test_freeze_and_resume_including_a_resume_after_the_read_only_time(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    lifecycle = _Lifecycle(integration_settings)
    event_id, organizer_id = uuid4(), uuid4()
    end_at = utc_now() + timedelta(days=1)
    lifecycle.events.events[event_id] = make_facts(
        event_id, organizer_id=organizer_id, end_at=end_at
    )

    def state(value: str) -> None:
        lifecycle.events.events[event_id] = make_facts(
            event_id, organizer_id=organizer_id, end_at=end_at, state=value
        )

    async with lifecycle.harness:
        await lifecycle.deliver(
            event_id, "events.event.published", published(event_id, organizer_id, end_at)
        )
        state("hidden")
        await lifecycle.deliver(event_id, "events.event.hidden", hidden(event_id, organizer_id))
        frozen = await _chat(integration_session_maker, event_id)
        state("published")
        await lifecycle.deliver(
            event_id,
            "events.event.published",
            published(event_id, organizer_id, end_at, is_resume=True),
        )
        resumed = await _chat(integration_session_maker, event_id)

        # An unpublish from review concerns no chat; from published it freezes again.
        state("draft")
        await lifecycle.deliver(
            event_id,
            "events.event.unpublished",
            unpublished(event_id, organizer_id, "under_review"),
        )
        assert (await _chat(integration_session_maker, event_id)).frozen_at is None
        await lifecycle.deliver(
            event_id, "events.event.unpublished", unpublished(event_id, organizer_id, "published")
        )
        refrozen = await _chat(integration_session_maker, event_id)

        # The read-only time passes while the chat is frozen; the resume keeps it read-only.
        await _execute(
            integration_session_maker,
            update(ChatModel)
            .where(ChatModel.event_id == event_id)
            .values(read_only_at=utc_now() - timedelta(minutes=1)),
        )
        state("published")
        await lifecycle.deliver(
            event_id,
            "events.event.published",
            published(event_id, organizer_id, end_at, is_resume=True),
        )
        late = await _chat(integration_session_maker, event_id)

        # The organizer then moves the end later: the chat opens again (chats.md §3).
        new_end = utc_now() + timedelta(days=2)
        await lifecycle.deliver(
            event_id, "events.event.changed", changed(event_id, organizer_id, end_at, new_end)
        )
        reopened = await _chat(integration_session_maker, event_id)

    assert (frozen.state, frozen.frozen_at is not None) == ("read_only", True)
    assert frozen.read_only_since == frozen.frozen_at
    assert (resumed.state, resumed.frozen_at, resumed.read_only_since) == ("open", None, None)
    assert (refrozen.state, refrozen.frozen_at is not None) == ("read_only", True)
    assert (late.state, late.frozen_at) == ("read_only", None)
    assert late.read_only_since == refrozen.read_only_since
    assert (reopened.state, reopened.read_only_since) == ("open", None)
    assert reopened.event_end_at == new_end
    assert reopened.read_only_at == new_end + timedelta(days=7)


@_async_test
async def test_a_stale_freeze_and_an_end_change_before_the_chat_exist_are_reconciled(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    lifecycle = _Lifecycle(integration_settings)
    event_id, organizer_id = uuid4(), uuid4()
    old_end = utc_now() + timedelta(days=1)
    new_end = old_end + timedelta(hours=4)
    cancelled_at = utc_now() - timedelta(minutes=5)

    async with lifecycle.harness:
        # The change and the cancellation are delivered before the publication.
        await lifecycle.deliver(
            event_id, "events.event.changed", changed(event_id, organizer_id, old_end, new_end)
        )
        await lifecycle.deliver(
            event_id, "events.event.cancelled", cancelled(event_id, organizer_id, cancelled_at)
        )
        lifecycle.events.events[event_id] = make_facts(
            event_id,
            organizer_id=organizer_id,
            end_at=new_end,
            state="cancelled",
            cancelled_at=cancelled_at,
        )
        await lifecycle.deliver(
            event_id, "events.event.published", published(event_id, organizer_id, old_end)
        )

        # A hide delivered after the event was published again is stale.
        other, other_end = uuid4(), utc_now() + timedelta(days=3)
        lifecycle.events.events[other] = make_facts(other, organizer_id=organizer_id)
        await lifecycle.deliver(
            other, "events.event.published", published(other, organizer_id, other_end)
        )
        await lifecycle.deliver(other, "events.event.hidden", hidden(other, organizer_id))

    chat = await _chat(integration_session_maker, event_id)
    assert chat.event_end_at == new_end
    assert (chat.cancelled_at, chat.read_only_at) == (
        cancelled_at,
        cancelled_at + timedelta(hours=48),
    )
    assert [m.system_event for m in await _messages(integration_session_maker, chat.id)] == [
        "event_cancelled"
    ]
    stale = await _chat(integration_session_maker, other)
    assert (stale.state, stale.frozen_at) == ("open", None)


@_async_test
async def test_data_purge_deletes_the_content_and_a_later_publication_never_recreates_it(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    lifecycle = _Lifecycle(integration_settings)
    event_id, organizer_id, reader = uuid4(), uuid4(), uuid4()
    end_at = utc_now() - timedelta(days=1)

    async with lifecycle.harness:
        await lifecycle.deliver(
            event_id, "events.event.published", published(event_id, organizer_id, end_at)
        )
        await lifecycle.deliver(
            event_id, "events.event.cancelled", cancelled(event_id, organizer_id, utc_now())
        )
        chat = await _chat(integration_session_maker, event_id)
        message = (await _messages(integration_session_maker, chat.id))[0]
        async with integration_session_maker() as session:
            session.add(
                ChatReadMarkerModel(
                    chat_id=chat.id,
                    user_id=reader,
                    last_read_message_id=message.id,
                    last_read_created_at=message.created_at,
                )
            )
            await session.commit()

        await lifecycle.deliver(
            event_id, "events.event.data_purged", data_purged(event_id, organizer_id)
        )
        await lifecycle.deliver(
            event_id, "events.event.published", published(event_id, organizer_id, end_at)
        )
        await lifecycle.deliver(
            event_id,
            "events.event.published",
            published(event_id, organizer_id, end_at, is_resume=True),
        )

    deleted = await _chat(integration_session_maker, event_id)
    assert deleted.id == chat.id
    assert (deleted.state, deleted.deleted_at is not None) == ("deleted", True)
    assert await _messages(integration_session_maker, chat.id) == []
    async with integration_session_maker() as session:
        markers = await session.scalars(
            select(ChatReadMarkerModel).where(ChatReadMarkerModel.chat_id == chat.id)
        )
        assert list(markers) == []
    assert len(await _created_events(integration_session_maker, event_id)) == 1


async def _waiting_on_advisory_lock(maker: SessionMaker) -> bool:
    async with maker() as session:
        waiting = await session.scalar(
            text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
        )
    return bool(waiting)


@_async_test
async def test_a_cancellation_that_runs_while_the_chat_is_created_waits_and_applies(
    integration_session_maker: SessionMaker,
) -> None:
    """The event lock serializes the reactions: a cancel delivered while the creating
    transaction is still open waits for it, then finds the chat (Decision D-CHT-7)."""
    event_id, organizer_id = uuid4(), uuid4()
    cancelled_at = utc_now()
    registry = build_event_registry()
    creator = AsyncSession(bind=integration_session_maker.kw["bind"])
    try:
        await CreateOrResumeChatUseCase(
            SqlAlchemyChatRepository(creator), FakeEventReader(), OutboxStore(creator, registry)
        ).execute(
            PublishedEvent(
                event_id=event_id,
                organizer_id=organizer_id,
                end_at=utc_now() + timedelta(days=1),
                published_at=utc_now(),
                is_resume=False,
            )
        )

        async def cancel() -> bool:
            async with integration_session_maker() as session:
                done = await CancelChatUseCase(SqlAlchemyChatRepository(session)).execute(
                    event_id, cancelled_at
                )
                await session.commit()
                return done

        cancelling = asyncio.create_task(cancel())
        for _ in range(500):  # until the cancel waits on the event lock (at most 10 s)
            if await _waiting_on_advisory_lock(integration_session_maker):
                break
            await asyncio.sleep(0.02)
        else:
            raise AssertionError("the cancellation never waited on the event lock")
        assert not cancelling.done()
        await creator.commit()
        assert await cancelling is True
    finally:
        await creator.close()

    chat = await _chat(integration_session_maker, event_id)
    assert chat.cancelled_at == cancelled_at
    assert [m.system_event for m in await _messages(integration_session_maker, chat.id)] == [
        "event_cancelled"
    ]
