"""`CloseChatsUseCase` with full-Protocol doubles (story 19-7; BRQ-09 R3, A3, AC5)."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from app.modules.chats.application.mappers.chat_message_mapper import utc_text
from app.modules.chats.application.use_cases.close_chats import CloseChatsUseCase
from app.modules.chats.domain.enums import ChatState
from tests.chats.fakes import (
    NOW,
    FakeMembership,
    FakeOutbox,
    FakeRealtimeStore,
    InMemoryChatRepository,
    make_chat,
)


def _use_case(
    chats: InMemoryChatRepository,
    memberships: FakeMembership,
    outbox: FakeOutbox,
    realtime: FakeRealtimeStore,
    *,
    batch_size: int = 500,
) -> CloseChatsUseCase:
    return CloseChatsUseCase(
        chats, memberships, outbox, realtime, clock=lambda: NOW, batch_size=batch_size
    )


def test_a_due_chat_becomes_read_only_and_emits_read_only_with_its_members() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    chat = chats.add(make_chat(read_only_at=NOW - timedelta(minutes=1)))
    member = uuid4()
    memberships = FakeMembership(going={(chat.event_id, member)})

    closed = asyncio.run(_use_case(chats, memberships, outbox, FakeRealtimeStore()).execute())

    stored = chats.chats[chat.event_id]
    assert (stored.state, stored.read_only_since) == (ChatState.READ_ONLY, NOW)
    assert [item.chat.id for item in closed] == [chat.id]
    assert set(closed[0].member_ids) == {chat.organizer_id, member}
    assert [(e.name, e.aggregate_id, dict(e.payload)) for e in outbox.events] == [
        (
            "chats.chat.read_only",
            chat.id,
            {"chat_id": chat.id, "event_id": chat.event_id, "read_only_at": chat.read_only_at},
        )
    ]


def test_a_chat_due_exactly_now_closes_and_one_due_later_stays_open() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    due = chats.add(make_chat(read_only_at=NOW))
    later = chats.add(make_chat(read_only_at=NOW + timedelta(seconds=1)))

    asyncio.run(_use_case(chats, FakeMembership(), outbox, FakeRealtimeStore()).execute())

    assert chats.chats[due.event_id].state == ChatState.READ_ONLY
    assert chats.chats[later.event_id].state == ChatState.OPEN
    assert [e.aggregate_id for e in outbox.events] == [due.id]


def test_read_only_frozen_and_deleted_chats_are_not_touched() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    past = NOW - timedelta(days=1)
    for chat in (
        make_chat(read_only_at=past, state=ChatState.READ_ONLY, read_only_since=past),
        make_chat(read_only_at=past, state=ChatState.READ_ONLY, frozen_at=past),
        make_chat(read_only_at=past, state=ChatState.DELETED, deleted_at=past),
    ):
        chats.add(chat)
    before = dict(chats.chats)

    closed = asyncio.run(_use_case(chats, FakeMembership(), outbox, FakeRealtimeStore()).execute())

    assert closed == []
    assert chats.chats == before
    assert outbox.events == []


def test_a_run_closes_at_most_the_batch_oldest_first() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    oldest = chats.add(make_chat(read_only_at=NOW - timedelta(hours=2)))
    newest = chats.add(make_chat(read_only_at=NOW - timedelta(hours=1)))

    asyncio.run(
        _use_case(chats, FakeMembership(), outbox, FakeRealtimeStore(), batch_size=1).execute()
    )

    assert chats.chats[oldest.event_id].state == ChatState.READ_ONLY
    assert chats.chats[newest.event_id].state == ChatState.OPEN


def test_publish_tells_only_connected_members_the_new_state_and_a_zero_unread() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    chat = chats.add(make_chat(read_only_at=NOW - timedelta(minutes=1)))
    online, offline = uuid4(), uuid4()
    memberships = FakeMembership(going={(chat.event_id, online), (chat.event_id, offline)})
    realtime = FakeRealtimeStore(connected={online})
    use_case = _use_case(chats, memberships, outbox, realtime)

    asyncio.run(use_case.publish(asyncio.run(use_case.execute())))

    assert [(f.user_id, dict(f.frame)) for f in realtime.published] == [
        (
            online,
            {
                "type": "chat_state_changed",
                "chat_id": str(chat.id),
                "state": "read_only",
                "read_only_at": utc_text(chat.read_only_at),
            },
        ),
        (
            online,
            {
                "type": "unread_changed",
                "chat_id": str(chat.id),
                "event_id": str(chat.event_id),
                "unread_count": 0,
            },
        ),
    ]


def test_publish_with_nothing_closed_touches_no_redis() -> None:
    realtime = FakeRealtimeStore(fail_publish=True)
    use_case = _use_case(InMemoryChatRepository(), FakeMembership(), FakeOutbox(), realtime)

    asyncio.run(use_case.publish([]))

    assert realtime.log == []


def test_a_redis_failure_at_publish_is_logged_and_the_closing_stands(
    caplog: pytest.LogCaptureFixture,
) -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    chat = chats.add(make_chat(read_only_at=NOW - timedelta(minutes=1)))
    realtime = FakeRealtimeStore(fail_publish=True, connected={chat.organizer_id})
    use_case = _use_case(chats, FakeMembership(), outbox, realtime)

    asyncio.run(use_case.publish(asyncio.run(use_case.execute())))

    assert chats.chats[chat.event_id].state == ChatState.READ_ONLY
    assert realtime.published == []
    assert "chat_state_publish_failed dependency=redis" in caplog.text
