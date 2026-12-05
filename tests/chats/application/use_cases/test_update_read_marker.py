"""`UpdateReadMarkerUseCase` with doubles (story 19-6; BRQ-09 S1, R4, R8, AC11, AC12; BRQ-08 R7,
AC12; Decisions D-CHT-25 to D-CHT-28)."""

import asyncio
import logging
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.modules.chats.application.dto import ReadMarkerDto, UpdateReadMarkerCommand
from app.modules.chats.application.use_cases.update_read_marker import UpdateReadMarkerUseCase
from app.modules.chats.domain.entities import Chat, ChatMessage, ChatReadMarker
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus, SystemEvent
from app.modules.chats.domain.exceptions import (
    ChatMembersOnlyError,
    ChatMessageNotFoundError,
    ChatNotFoundError,
)
from tests.chats.fakes import (
    NOW,
    FakeAccounts,
    FakeBlocks,
    FakeMembership,
    FakeOutbox,
    FakeRealtimeStore,
    FakeUnitOfWork,
    InMemoryChatMessageRepository,
    InMemoryChatRepository,
    make_chat,
)


def _message(chat: Chat, minutes: int, author_id: UUID | None = None, **values: Any) -> ChatMessage:
    message = ChatMessage(
        id=uuid4(),
        chat_id=chat.id,
        kind=MessageKind.USER,
        author_id=author_id or uuid4(),
        system_event=None,
        text="Hello",
        contains_link=False,
        client_message_id=None,
        status=MessageStatus.SENT,
        created_at=NOW + timedelta(minutes=minutes),
    )
    return replace(message, **values)


@dataclass
class _World:
    chat: Chat = field(default_factory=make_chat)
    member: UUID = field(default_factory=uuid4)
    log: list[str] = field(default_factory=list)
    chats: InMemoryChatRepository = field(default_factory=InMemoryChatRepository)
    history: InMemoryChatMessageRepository = field(default_factory=InMemoryChatMessageRepository)
    memberships: FakeMembership = field(default_factory=FakeMembership)
    blocks: FakeBlocks = field(default_factory=FakeBlocks)
    outbox: FakeOutbox = field(default_factory=FakeOutbox)
    realtime: FakeRealtimeStore = field(default_factory=FakeRealtimeStore)
    accounts: FakeAccounts = field(default_factory=FakeAccounts)

    def __post_init__(self) -> None:
        self.chats.add(self.chat)
        self.memberships.going.add((self.chat.event_id, self.member))
        self.unit_of_work = FakeUnitOfWork(self.log)

    def message(self, minutes: int, **values: Any) -> ChatMessage:
        message = _message(self.chat, minutes, **values)
        self.history.stored.append(message)
        return message

    def use_case(self) -> UpdateReadMarkerUseCase:
        return UpdateReadMarkerUseCase(
            self.chats,
            self.history,
            self.memberships,
            self.blocks,
            self.realtime,
            self.outbox,
            self.unit_of_work,
            self.accounts,
            clock=lambda: NOW + timedelta(hours=1),
        )

    def mark(
        self, message_id: UUID, request_id: UUID | None = None, user: UUID | None = None
    ) -> ReadMarkerDto:
        command = UpdateReadMarkerCommand(self.chat.id, message_id, request_id)
        return asyncio.run(self.use_case().execute(user or self.member, command))


def test_a_first_marker_is_stored_counted_emitted_and_published_after_commit() -> None:
    world = _World()
    message = world.message(1)
    world.chats.unread = 2

    result = world.mark(message.id)

    assert (result.chat_id, result.last_read_message_id, result.unread_count) == (
        world.chat.id,
        message.id,
        2,
    )
    stored = world.chats.markers[(world.chat.id, world.member)]
    assert stored == ChatReadMarker(
        world.chat.id, world.member, message.id, message.created_at, NOW + timedelta(hours=1)
    )
    (query,) = world.chats.unread_queries
    assert (query.after, query.excluded_author_ids) == (message.created_at, frozenset())
    (event,) = world.outbox.events
    assert event.name == "chats.read_marker.moved"
    assert event.aggregate_id == world.chat.id
    assert dict(event.payload) == {
        "chat_id": world.chat.id,
        "event_id": world.chat.event_id,
        "user_id": world.member,
        "last_read_message_id": message.id,
        "unread_count": 2,
    }
    assert world.log == ["commit"]
    (frame,) = world.realtime.published
    assert frame.user_id == world.member
    assert frame.frame == {
        "type": "unread_changed",
        "chat_id": str(world.chat.id),
        "event_id": str(world.chat.event_id),
        "unread_count": 2,
    }


def test_an_older_or_the_same_message_leaves_the_marker_and_emits_nothing() -> None:
    world = _World()
    older, newer = world.message(1), world.message(2)
    world.mark(newer.id)
    world.outbox.events.clear()
    world.realtime.published.clear()

    for message_id in (older.id, newer.id):
        result = world.mark(message_id)

        assert result.last_read_message_id == newer.id
    assert world.chats.markers[(world.chat.id, world.member)].last_read_message_id == newer.id
    assert world.outbox.events == []
    assert world.realtime.published == []
    assert world.unit_of_work.commits == 3


def test_a_socket_frame_gets_read_marker_updated_even_when_nothing_moved() -> None:
    world = _World()
    message = world.message(1)
    world.mark(message.id)
    world.realtime.published.clear()
    request_id = uuid4()

    world.mark(message.id, request_id)

    (frame,) = world.realtime.published
    assert frame.frame == {
        "type": "read_marker_updated",
        "request_id": str(request_id),
        "marker": {
            "chat_id": str(world.chat.id),
            "last_read_message_id": str(message.id),
            "unread_count": 0,
        },
    }


def test_the_unread_count_excludes_the_authors_the_caller_blocked() -> None:
    world = _World()
    blocked = uuid4()
    world.blocks.pairs.add((world.member, blocked))
    message = world.message(1)

    world.mark(message.id)

    (query,) = world.chats.unread_queries
    assert query.excluded_author_ids == frozenset({blocked})


@pytest.mark.parametrize(
    "chat_values",
    [{"state": ChatState.READ_ONLY, "read_only_since": NOW}, {"frozen_at": NOW}],
)
def test_a_read_only_or_frozen_chat_takes_the_marker_and_reports_zero(
    chat_values: dict[str, Any],
) -> None:
    world = _World(chat=replace(make_chat(), **chat_values))
    message = world.message(1)
    world.chats.unread = 5

    result = world.mark(message.id)

    assert result.unread_count == 0
    assert world.chats.unread_queries == []
    assert (world.chat.id, world.member) in world.chats.markers
    (event,) = world.outbox.events
    assert event.payload["unread_count"] == 0


def test_a_system_message_and_a_removed_message_can_be_the_marker() -> None:
    world = _World()
    system = world.message(
        1,
        kind=MessageKind.SYSTEM,
        author_id=None,
        text=None,
        system_event=SystemEvent.EVENT_CANCELLED,
    )
    removed = world.message(2, status=MessageStatus.REMOVED_BY_MODERATOR)

    assert world.mark(system.id).last_read_message_id == system.id
    assert world.mark(removed.id).last_read_message_id == removed.id


def test_a_hidden_message_a_blocked_authors_message_and_another_chats_message_are_not_found() -> (
    None
):
    world = _World()
    blocked = uuid4()
    world.blocks.pairs.add((world.member, blocked))
    hidden = world.message(1, status=MessageStatus.HIDDEN_PENDING_REVIEW)
    of_blocked = world.message(2, author_id=blocked)
    elsewhere = _message(make_chat(), 3)
    world.history.stored.append(elsewhere)

    for message_id in (hidden.id, of_blocked.id, elsewhere.id, uuid4()):
        with pytest.raises(ChatMessageNotFoundError):
            world.mark(message_id)
    assert world.chats.markers == {}
    assert world.outbox.events == []
    assert world.log == []


def test_a_non_member_a_missing_chat_and_a_deleted_chat_are_refused_first() -> None:
    world = _World()
    message = world.message(1)

    with pytest.raises(ChatMembersOnlyError):
        world.mark(message.id, user=uuid4())
    with pytest.raises(ChatNotFoundError):
        asyncio.run(
            world.use_case().execute(world.member, UpdateReadMarkerCommand(uuid4(), message.id))
        )
    world.chats.add(replace(world.chat, state=ChatState.DELETED, deleted_at=NOW))
    with pytest.raises(ChatNotFoundError):
        world.mark(message.id)
    assert world.chats.markers == {}


def test_the_organizer_is_a_member() -> None:
    world = _World()
    message = world.message(1)

    result = world.mark(message.id, user=world.chat.organizer_id)

    assert result.last_read_message_id == message.id


def test_a_redis_failure_after_commit_keeps_the_marker(caplog: pytest.LogCaptureFixture) -> None:
    world = _World()
    world.realtime.fail_publish = True
    message = world.message(1)

    with caplog.at_level(logging.WARNING):
        result = world.mark(message.id, uuid4())

    assert result.last_read_message_id == message.id
    assert world.log == ["commit"]
    assert "chat_read_marker_publish_failed" in caplog.text


def test_an_erased_account_never_recreates_a_marker() -> None:
    world = _World()
    message = world.message(1)
    world.accounts.erased.add(world.member)

    with pytest.raises(ChatMembersOnlyError):
        world.mark(message.id)

    assert world.chats.markers == {}
    assert world.outbox.events == []
    assert world.log == []
    assert world.realtime.published == []


def test_an_erased_account_is_asked_only_when_the_marker_would_move() -> None:
    world = _World()
    message = world.message(1)
    world.mark(message.id)
    world.accounts.erased.add(world.member)

    result = world.mark(message.id)

    assert result.last_read_message_id == message.id
