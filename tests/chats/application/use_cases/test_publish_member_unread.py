"""`PublishMemberUnreadUseCase` (story 19-9; BRQ-09 R8, AC12; Decision D-CHT-57)."""

import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

from app.modules.chats.application.use_cases.publish_member_unread import (
    PublishMemberUnreadUseCase,
)
from app.modules.chats.domain.entities import ChatReadMarker
from tests.chats.fakes import (
    NOW,
    AfterCommitRecorder,
    FakeBlocks,
    FakeMembership,
    FakeRealtimeStore,
    InMemoryChatRepository,
    make_chat,
)


def _run(
    chats: InMemoryChatRepository,
    memberships: FakeMembership,
    blocks: FakeBlocks,
    realtime: FakeRealtimeStore,
    event_id: UUID,
    user_id: UUID,
) -> bool:
    after_commit = AfterCommitRecorder()
    use_case = PublishMemberUnreadUseCase(chats, memberships, blocks, realtime, after_commit)
    queued = asyncio.run(use_case.execute(event_id, user_id))
    assert realtime.published == []
    asyncio.run(after_commit.commit())
    return queued


def test_a_new_member_gets_the_count_by_the_formula_after_the_commit() -> None:
    chats = InMemoryChatRepository(unread=4)
    chat = chats.add(make_chat())
    member, blocked = uuid4(), uuid4()
    marked = NOW - timedelta(minutes=5)
    chats.markers[(chat.id, member)] = ChatReadMarker(
        chat_id=chat.id,
        user_id=member,
        last_read_message_id=uuid4(),
        last_read_created_at=marked,
        updated_at=marked,
    )
    realtime = FakeRealtimeStore()

    queued = _run(
        chats,
        FakeMembership(going={(chat.event_id, member)}),
        FakeBlocks(pairs={(member, blocked)}),
        realtime,
        chat.event_id,
        member,
    )

    assert queued is True
    assert [(f.user_id, dict(f.frame)) for f in realtime.published] == [
        (
            member,
            {
                "type": "unread_changed",
                "chat_id": str(chat.id),
                "event_id": str(chat.event_id),
                "unread_count": 4,
            },
        )
    ]
    query = chats.unread_queries[-1]
    assert (query.after, set(query.excluded_author_ids)) == (marked, {blocked})


def test_a_read_only_chat_reports_zero_without_counting() -> None:
    chats = InMemoryChatRepository(unread=4)
    chat = chats.add(make_chat(frozen_at=NOW))
    member = uuid4()
    realtime = FakeRealtimeStore()

    _run(
        chats,
        FakeMembership(going={(chat.event_id, member)}),
        FakeBlocks(),
        realtime,
        chat.event_id,
        member,
    )

    assert realtime.published[0].frame["unread_count"] == 0
    assert chats.unread_queries == []


def test_a_user_gone_again_or_an_event_without_a_chat_gets_nothing() -> None:
    chats = InMemoryChatRepository()
    chat = chats.add(make_chat())
    realtime = FakeRealtimeStore()

    assert _run(chats, FakeMembership(), FakeBlocks(), realtime, chat.event_id, uuid4()) is False
    assert _run(chats, FakeMembership(), FakeBlocks(), realtime, uuid4(), uuid4()) is False
    assert realtime.published == []
