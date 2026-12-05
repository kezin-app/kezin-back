"""`PublishBlockerUnreadUseCase` (story 19-9; BRQ-09 R4, AC12; BRQ-11 R6; Decision D-CHT-59)."""

import asyncio
from uuid import UUID, uuid4

from app.modules.chats.application.use_cases.publish_blocker_unread import (
    PublishBlockerUnreadUseCase,
)
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus
from tests.chats.fakes import (
    NOW,
    AfterCommitRecorder,
    FakeBlocks,
    FakeMembership,
    FakeRealtimeStore,
    InMemoryChatRepository,
    make_chat,
)


def _say(
    chats: InMemoryChatRepository,
    chat: Chat,
    author_id: UUID,
    status: MessageStatus = MessageStatus.SENT,
) -> None:
    chats.messages.append(
        ChatMessage(
            id=uuid4(),
            chat_id=chat.id,
            kind=MessageKind.USER,
            author_id=author_id,
            system_event=None,
            text="Hello",
            contains_link=False,
            client_message_id=None,
            status=status,
            created_at=NOW,
        )
    )


def _run(
    chats: InMemoryChatRepository,
    memberships: FakeMembership,
    blocks: FakeBlocks,
    realtime: FakeRealtimeStore,
    blocker: UUID,
    blocked: UUID,
) -> int:
    after_commit = AfterCommitRecorder()
    use_case = PublishBlockerUnreadUseCase(chats, memberships, blocks, realtime, after_commit)
    queued = asyncio.run(use_case.execute(blocker, blocked))
    assert realtime.published == []
    asyncio.run(after_commit.commit())
    return queued


def test_the_blocker_gets_the_current_count_of_every_shared_chat_the_blocked_user_wrote_in() -> (
    None
):
    chats = InMemoryChatRepository()
    blocker, blocked = uuid4(), uuid4()
    shared = chats.add(make_chat())
    organized = chats.add(make_chat(organizer_id=blocker))
    not_member = chats.add(make_chat())
    silent = chats.add(make_chat())
    frozen = chats.add(make_chat(frozen_at=NOW))
    removed_only = chats.add(make_chat())
    for chat in (shared, organized, not_member, frozen):
        _say(chats, chat, blocked)
    _say(chats, removed_only, blocked, status=MessageStatus.REMOVED_BY_MODERATOR)
    _say(chats, silent, uuid4())
    chats.unread_by_chat = {shared.id: 3}
    memberships = FakeMembership(
        going={(c.event_id, blocker) for c in (shared, silent, frozen, removed_only)}
    )
    blocks = FakeBlocks(pairs={(blocker, blocked)})
    realtime = FakeRealtimeStore()

    assert _run(chats, memberships, blocks, realtime, blocker, blocked) == 2

    assert sorted(
        ((f.user_id, f.frame["chat_id"], f.frame["unread_count"]) for f in realtime.published),
        key=str,
    ) == sorted([(blocker, str(shared.id), 3), (blocker, str(organized.id), 0)], key=str)
    assert all(f.frame["type"] == "unread_changed" for f in realtime.published)
    assert chats.batch_unread_queries == [
        (blocker, frozenset({shared.id, organized.id}), frozenset({blocked}))
    ]


def test_an_unblock_reads_the_blocks_as_they_are_now() -> None:
    chats = InMemoryChatRepository()
    blocker, blocked = uuid4(), uuid4()
    chat = chats.add(make_chat(organizer_id=blocker))
    _say(chats, chat, blocked)
    chats.unread_by_chat = {chat.id: 1}
    realtime = FakeRealtimeStore()

    assert _run(chats, FakeMembership(), FakeBlocks(), realtime, blocker, blocked) == 1

    assert realtime.published[0].frame["unread_count"] == 1
    assert chats.batch_unread_queries == [(blocker, frozenset({chat.id}), frozenset())]


def test_no_shared_chat_or_a_deleted_one_sends_nothing() -> None:
    chats = InMemoryChatRepository()
    blocker, blocked = uuid4(), uuid4()
    deleted = chats.add(make_chat(organizer_id=blocker, state=ChatState.DELETED))
    _say(chats, deleted, blocked)
    realtime = FakeRealtimeStore()

    assert _run(chats, FakeMembership(), FakeBlocks(), realtime, blocker, blocked) == 0
    assert _run(chats, FakeMembership(), FakeBlocks(), realtime, blocker, blocker) == 0
    assert realtime.published == []
    assert chats.batch_unread_queries == []
