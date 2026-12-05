"""`queue_chat_state_frames` and the lifecycle use cases that call it (story 19-9; chats.yaml
`ChatSocketChatStateChangedFrame`; BRQ-09 R3, A3, AC5; Decision D-CHT-61)."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

from app.modules.chats.application.dto import ChatStateRealtime, PublishedEvent
from app.modules.chats.application.mappers.chat_message_mapper import utc_text
from app.modules.chats.application.operations.queue_chat_state_frames_operation import (
    queue_chat_state_frames,
)
from app.modules.chats.application.use_cases.cancel_chat import CancelChatUseCase
from app.modules.chats.application.use_cases.create_or_resume_chat import (
    CreateOrResumeChatUseCase,
)
from app.modules.chats.application.use_cases.freeze_chat import FreezeChatUseCase
from app.modules.chats.application.use_cases.update_chat_end import UpdateChatEndUseCase
from app.modules.chats.domain.enums import ChatState
from tests.chats.fakes import (
    NOW,
    AfterCommitRecorder,
    FakeBlocks,
    FakeEventReader,
    FakeMembership,
    FakeOutbox,
    FakeRealtimeStore,
    InMemoryChatRepository,
    make_chat,
)


def _deps(
    memberships: FakeMembership,
    realtime: FakeRealtimeStore,
    chats: InMemoryChatRepository | None = None,
    blocks: FakeBlocks | None = None,
) -> tuple[ChatStateRealtime, AfterCommitRecorder]:
    after_commit = AfterCommitRecorder()
    deps = ChatStateRealtime(
        chats=chats or InMemoryChatRepository(),
        memberships=memberships,
        blocks=blocks or FakeBlocks(),
        realtime=realtime,
        after_commit=after_commit,
    )
    return deps, after_commit


def test_a_freeze_tells_connected_members_the_read_only_state_and_a_zero_unread() -> None:
    chats = InMemoryChatRepository()
    chat = chats.add(make_chat())
    online, offline = uuid4(), uuid4()
    memberships = FakeMembership(going={(chat.event_id, online), (chat.event_id, offline)})
    realtime = FakeRealtimeStore(connected={online, chat.organizer_id})
    deps, after_commit = _deps(memberships, realtime)

    frozen = asyncio.run(
        FreezeChatUseCase(chats, FakeEventReader(), state_frames=deps).execute(chat.event_id, NOW)
    )

    assert frozen is True
    assert realtime.published == []
    asyncio.run(after_commit.commit())
    state = {
        "type": "chat_state_changed",
        "chat_id": str(chat.id),
        "state": "read_only",
        "read_only_at": utc_text(chat.read_only_at),
    }
    unread = {
        "type": "unread_changed",
        "chat_id": str(chat.id),
        "event_id": str(chat.event_id),
        "unread_count": 0,
    }
    assert sorted(((f.user_id, f.frame["type"]) for f in realtime.published), key=str) == sorted(
        [
            (u, t)
            for u in (online, chat.organizer_id)
            for t in ("chat_state_changed", "unread_changed")
        ],
        key=str,
    )
    assert {tuple(sorted(f.frame.items())) for f in realtime.published} == {
        tuple(sorted(state.items())),
        tuple(sorted(unread.items())),
    }


def test_a_moved_end_sends_the_new_closing_time_without_an_unread_frame() -> None:
    chats = InMemoryChatRepository()
    chat = chats.add(make_chat())
    realtime = FakeRealtimeStore(connected={chat.organizer_id})
    deps, after_commit = _deps(FakeMembership(), realtime)
    new_end = chat.event_end_at + timedelta(hours=2)

    moved = asyncio.run(
        UpdateChatEndUseCase(chats, clock=lambda: NOW, state_frames=deps).execute(
            chat.event_id, new_end
        )
    )
    asyncio.run(after_commit.commit())

    assert moved is True
    stored = chats.chats[chat.event_id]
    assert [dict(f.frame) for f in realtime.published] == [
        {
            "type": "chat_state_changed",
            "chat_id": str(chat.id),
            "state": "open",
            "read_only_at": utc_text(stored.read_only_at),
        }
    ]


def test_a_cancellation_sends_the_new_closing_time() -> None:
    chats = InMemoryChatRepository()
    chat = chats.add(make_chat())
    realtime = FakeRealtimeStore(connected={chat.organizer_id})
    deps, after_commit = _deps(FakeMembership(), realtime)

    asyncio.run(
        CancelChatUseCase(chats, clock=lambda: NOW, state_frames=deps).execute(chat.event_id, NOW)
    )
    asyncio.run(after_commit.commit())

    assert [f.frame["read_only_at"] for f in realtime.published] == [
        utc_text(NOW + timedelta(hours=48))
    ]


def test_a_resume_sends_the_open_state_and_each_connected_members_count() -> None:
    chats = InMemoryChatRepository(unread=2)
    chat = chats.add(
        make_chat(
            state=ChatState.READ_ONLY,
            frozen_at=NOW - timedelta(hours=1),
            read_only_since=NOW - timedelta(hours=1),
        )
    )
    member, blocked = uuid4(), uuid4()
    realtime = FakeRealtimeStore(connected={chat.organizer_id})
    deps, after_commit = _deps(
        FakeMembership(going={(chat.event_id, member)}),
        realtime,
        chats,
        FakeBlocks(pairs={(chat.organizer_id, blocked)}),
    )

    asyncio.run(
        CreateOrResumeChatUseCase(
            chats, FakeEventReader(), FakeOutbox(), clock=lambda: NOW, state_frames=deps
        ).execute(
            PublishedEvent(
                event_id=chat.event_id,
                organizer_id=chat.organizer_id,
                end_at=chat.event_end_at,
                published_at=NOW,
                is_resume=True,
            )
        )
    )
    asyncio.run(after_commit.commit())

    assert [(f.user_id, f.frame["type"]) for f in realtime.published] == [
        (chat.organizer_id, "chat_state_changed"),
        (chat.organizer_id, "unread_changed"),
    ]
    assert realtime.published[0].frame["state"] == "open"
    assert realtime.published[1].frame["unread_count"] == 2
    assert {(q.user_id, q.excluded_author_ids) for q in chats.unread_queries} == {
        (chat.organizer_id, frozenset({blocked})),
        (member, frozenset()),
    }


def test_an_unchanged_or_deleted_chat_and_a_use_case_without_realtime_send_nothing() -> None:
    chat = make_chat()
    realtime = FakeRealtimeStore(connected={chat.organizer_id})
    deps, after_commit = _deps(FakeMembership(), realtime)

    asyncio.run(queue_chat_state_frames(chat, chat, deps))
    asyncio.run(
        queue_chat_state_frames(chat, replace(chat, state=ChatState.DELETED, deleted_at=NOW), deps)
    )
    asyncio.run(queue_chat_state_frames(chat, replace(chat, frozen_at=NOW), None))

    assert after_commit.callbacks == []


def test_a_redis_failure_after_the_commit_is_logged_not_raised() -> None:
    chat = make_chat()
    realtime = FakeRealtimeStore(connected={chat.organizer_id}, fail_publish=True)
    deps, after_commit = _deps(FakeMembership(), realtime)

    asyncio.run(queue_chat_state_frames(chat, replace(chat, frozen_at=NOW), deps))
    asyncio.run(after_commit.commit())

    assert realtime.published == []
