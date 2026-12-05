"""`RevokeChatMembershipUseCase` (story 19-9; BRQ-09 A2, AC4; Decision D-CHT-56)."""

import asyncio
from uuid import UUID, uuid4

from app.modules.chats.application.use_cases.revoke_chat_membership import (
    RevokeChatMembershipUseCase,
)
from app.modules.chats.domain.enums import ChatState
from tests.chats.fakes import (
    AfterCommitRecorder,
    FakeMembership,
    FakeRealtimeStore,
    FakeSocketRegistry,
    InMemoryChatRepository,
    make_chat,
)


def _run(
    chats: InMemoryChatRepository,
    memberships: FakeMembership,
    realtime: FakeRealtimeStore,
    registry: FakeSocketRegistry,
    event_id: UUID,
    user_id: UUID,
) -> bool:
    after_commit = AfterCommitRecorder()
    use_case = RevokeChatMembershipUseCase(chats, memberships, realtime, registry, after_commit)
    queued = asyncio.run(use_case.execute(event_id, user_id))
    assert realtime.published == []
    asyncio.run(after_commit.commit())
    return queued


def test_a_left_participant_gets_membership_revoked_and_loses_presence_after_the_commit() -> None:
    chats = InMemoryChatRepository()
    chat = chats.add(make_chat())
    leaver, other = uuid4(), uuid4()
    realtime = FakeRealtimeStore()
    first, second, others = uuid4(), uuid4(), uuid4()
    registry = FakeSocketRegistry(
        presence={chat.id: {(leaver, first), (leaver, second), (other, others)}}
    )

    queued = _run(chats, FakeMembership(), realtime, registry, chat.event_id, leaver)

    assert queued is True
    assert [(f.user_id, dict(f.frame)) for f in realtime.published] == [
        (leaver, {"type": "membership_revoked", "chat_id": str(chat.id)})
    ]
    assert registry.presence[chat.id] == {(other, others)}


def test_a_user_who_is_a_member_again_or_the_organizer_keeps_the_chat() -> None:
    chats = InMemoryChatRepository()
    chat = chats.add(make_chat())
    rejoined = uuid4()
    memberships = FakeMembership(going={(chat.event_id, rejoined)})
    realtime = FakeRealtimeStore()

    for user in (rejoined, chat.organizer_id):
        assert (
            _run(chats, memberships, realtime, FakeSocketRegistry(), chat.event_id, user) is False
        )
    assert realtime.published == []


def test_no_chat_or_a_deleted_chat_sends_nothing() -> None:
    chats = InMemoryChatRepository()
    deleted = chats.add(make_chat(state=ChatState.DELETED))
    realtime = FakeRealtimeStore()

    for event_id in (uuid4(), deleted.event_id):
        assert (
            _run(chats, FakeMembership(), realtime, FakeSocketRegistry(), event_id, uuid4())
            is False
        )
    assert realtime.published == []


def test_redis_failures_after_the_commit_are_logged_and_the_presence_cleanup_still_runs() -> None:
    chats = InMemoryChatRepository()
    chat = chats.add(make_chat())
    leaver, connection = uuid4(), uuid4()
    registry = FakeSocketRegistry(presence={chat.id: {(leaver, connection)}})

    _run(
        chats,
        FakeMembership(),
        FakeRealtimeStore(fail_publish=True),
        registry,
        chat.event_id,
        leaver,
    )

    assert registry.presence[chat.id] == set()
    failing = FakeSocketRegistry(fail=True)
    assert _run(chats, FakeMembership(), FakeRealtimeStore(), failing, chat.event_id, leaver)
