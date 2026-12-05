"""`ApplyMessageModerationUseCase` with doubles (story 19-10; BRQ-09 S2 step 3, A11, R4, R8,
AC10, AC12; BRQ-13 A10; Decisions D-CHT-35 to D-CHT-37)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.modules.chats.application.dto import MessageModerationCommand
from app.modules.chats.application.use_cases.apply_message_moderation import (
    ApplyMessageModerationUseCase,
)
from app.modules.chats.domain.entities import Chat, ChatMessage, ChatReadMarker
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus, SystemEvent
from app.modules.chats.domain.rules.message_moderation import MessageModerationKind
from tests.chats.fakes import (
    NOW,
    FakeBlocks,
    FakeMembership,
    FakeOutbox,
    FakeRealtimeStore,
    InMemoryChatRepository,
    InMemoryMessageModerationRepository,
    make_chat,
)

HIDE = MessageModerationKind.HIDE
REMOVE = MessageModerationKind.REMOVE
AT = NOW + timedelta(hours=1)


@dataclass
class _World:
    chat: Chat = field(default_factory=make_chat)
    author: UUID = field(default_factory=uuid4)
    member: UUID = field(default_factory=uuid4)
    chats: InMemoryChatRepository = field(default_factory=InMemoryChatRepository)
    messages: InMemoryMessageModerationRepository = field(
        default_factory=InMemoryMessageModerationRepository
    )
    memberships: FakeMembership = field(default_factory=FakeMembership)
    blocks: FakeBlocks = field(default_factory=FakeBlocks)
    outbox: FakeOutbox = field(default_factory=FakeOutbox)
    realtime: FakeRealtimeStore = field(default_factory=FakeRealtimeStore)
    pending: list[Callable[[], Awaitable[None]]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.chats.add(self.chat)
        self.memberships.going |= {
            (self.chat.event_id, self.author),
            (self.chat.event_id, self.member),
        }

    def message(self, **values: Any) -> ChatMessage:
        message = ChatMessage(
            id=uuid4(),
            chat_id=self.chat.id,
            kind=MessageKind.USER,
            author_id=self.author,
            system_event=None,
            text="Hello",
            contains_link=False,
            client_message_id=None,
            status=MessageStatus.SENT,
            created_at=NOW,
        )
        return self.messages.add(replace(message, **values))

    def use_case(self) -> ApplyMessageModerationUseCase:
        return ApplyMessageModerationUseCase(
            self.chats,
            self.messages,
            self.memberships,
            self.blocks,
            self.realtime,
            self.outbox,
            self.pending.append,
        )

    def run(self, message: ChatMessage, action: MessageModerationKind, **values: Any) -> bool:
        command = MessageModerationCommand(
            action_id=uuid4(),
            message_id=message.id,
            action=action,
            restores=values.pop("restores", False),
            case_id=values.pop("case_id", uuid4()),
            at=AT,
        )
        return asyncio.run(self.use_case().execute(replace(command, **values)))

    def commit(self) -> None:
        async def run_all() -> None:
            for callback in self.pending:
                await callback()

        asyncio.run(run_all())
        self.pending.clear()

    def frames(self) -> list[tuple[UUID, dict[str, Any]]]:
        return [(frame.user_id, dict(frame.frame)) for frame in self.realtime.published]


def _removed_frame(world: _World, message: ChatMessage, visibility: str) -> dict[str, Any]:
    return {
        "type": "message_removed",
        "chat_id": str(world.chat.id),
        "message_id": str(message.id),
        "visibility": visibility,
    }


def test_a_hide_at_triage_hides_emits_and_tells_every_member_after_the_commit() -> None:
    world = _World()
    world.chats.unread = 2
    message = world.message()
    case_id = uuid4()

    assert world.run(message, HIDE, case_id=case_id)

    stored = world.messages.moderation[message.id]
    assert (stored.status, stored.hidden_at, stored.moderation_case_id) == (
        MessageStatus.HIDDEN_PENDING_REVIEW,
        AT,
        case_id,
    )
    assert (stored.removed_at, stored.removed_by_staff_id) == (None, None)
    assert world.messages.locked == [message.id]
    [event] = world.outbox.events
    assert event.name == "chats.message.removed"
    assert event.payload["visibility"] == "hidden"
    assert event.payload["case_id"] == case_id
    assert world.realtime.published == []

    world.commit()

    frame = _removed_frame(world, message, "hidden")
    published = world.frames()
    receivers = {world.author, world.member, world.chat.organizer_id}
    assert {user for user, body in published if body == frame} == receivers
    unread = [(user, body) for user, body in published if body["type"] == "unread_changed"]
    assert {user for user, _ in unread} == {world.member, world.chat.organizer_id}
    assert all(body["unread_count"] == 2 for _, body in unread)


def test_a_removal_of_a_hidden_message_keeps_the_hide_time_and_changes_no_count() -> None:
    world = _World()
    message = world.message()
    first_case = uuid4()
    world.run(message, HIDE, case_id=first_case)
    world.commit()
    world.realtime.published.clear()

    assert world.run(message, REMOVE, case_id=None)
    world.commit()

    stored = world.messages.moderation[message.id]
    assert stored.status == MessageStatus.REMOVED_BY_MODERATOR
    assert (stored.hidden_at, stored.removed_at, stored.moderation_case_id) == (
        AT,
        AT,
        first_case,
    )
    assert stored.removed_by_staff_id is None
    assert world.outbox.events[-1].payload["visibility"] == "removed_by_moderator"
    assert {body["type"] for _, body in world.frames()} == {"message_removed"}


def test_a_restore_clears_the_columns_emits_nothing_and_updates_the_counts() -> None:
    world = _World()
    world.chats.unread = 1
    message = world.message()
    world.run(message, REMOVE)
    world.commit()
    world.realtime.published.clear()
    world.outbox.events.clear()

    assert world.run(message, REMOVE, restores=True, case_id=None)
    world.commit()

    stored = world.messages.moderation[message.id]
    assert stored == replace(
        stored,
        status=MessageStatus.SENT,
        hidden_at=None,
        moderation_case_id=None,
        removed_at=None,
        removed_by_staff_id=None,
    )
    assert world.outbox.events == []
    assert {body["type"] for _, body in world.frames()} == {"unread_changed"}


@pytest.mark.parametrize(
    ("status", "action", "restores"),
    [
        (MessageStatus.HIDDEN_PENDING_REVIEW, HIDE, False),
        (MessageStatus.REMOVED_BY_MODERATOR, REMOVE, False),
        (MessageStatus.REMOVED_BY_MODERATOR, HIDE, False),
        (MessageStatus.SENT, HIDE, True),
        (MessageStatus.REMOVED_BY_MODERATOR, HIDE, True),
    ],
)
def test_a_repeated_or_stale_action_changes_nothing(
    status: MessageStatus, action: MessageModerationKind, restores: bool
) -> None:
    world = _World()
    message = world.message(status=status)
    before = world.messages.moderation[message.id]

    assert not world.run(message, action, restores=restores)

    assert world.messages.moderation[message.id] == before
    assert world.outbox.events == []
    assert world.pending == []


def test_a_system_message_an_unknown_message_and_a_deleted_chat_change_nothing() -> None:
    world = _World()
    system = world.message(kind=MessageKind.SYSTEM, author_id=None, text=None)
    system = replace(system, system_event=SystemEvent.EVENT_CANCELLED)
    world.messages.messages[system.id] = system
    assert not world.run(system, HIDE)
    unknown = replace(world.message(), id=uuid4())
    assert not world.run(unknown, HIDE)

    deleted = _World()
    deleted.chats.chats[deleted.chat.event_id] = replace(deleted.chat, state=ChatState.DELETED)
    message = deleted.message()
    assert not deleted.run(message, REMOVE)
    assert deleted.messages.moderation[message.id].status == MessageStatus.SENT


def test_members_who_blocked_the_author_and_members_past_the_message_get_no_frame() -> None:
    world = _World()
    blocker, reader = uuid4(), uuid4()
    world.memberships.going |= {(world.chat.event_id, blocker), (world.chat.event_id, reader)}
    world.blocks.pairs.add((blocker, world.author))
    message = world.message()
    world.chats.markers[(world.chat.id, reader)] = ChatReadMarker(
        chat_id=world.chat.id,
        user_id=reader,
        last_read_message_id=message.id,
        last_read_created_at=message.created_at,
        updated_at=NOW,
    )

    world.run(message, REMOVE)
    world.commit()

    published = world.frames()
    assert blocker not in {user for user, _ in published}
    assert (reader, _removed_frame(world, message, "removed_by_moderator")) in published
    unread_users = {user for user, body in published if body["type"] == "unread_changed"}
    assert unread_users == {world.member, world.chat.organizer_id}


def test_a_read_only_chat_gets_the_removal_frame_but_no_unread_change() -> None:
    world = _World(chat=make_chat(state=ChatState.READ_ONLY))
    message = world.message()

    world.run(message, HIDE)
    world.commit()

    assert {body["type"] for _, body in world.frames()} == {"message_removed"}


def test_a_redis_failure_after_the_commit_is_logged_and_the_moderation_stays(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = _World()
    world.realtime.fail_publish = True
    message = world.message()

    assert world.run(message, HIDE)
    with caplog.at_level(logging.WARNING):
        world.commit()

    assert world.messages.moderation[message.id].status == MessageStatus.HIDDEN_PENDING_REVIEW
    assert "chat_moderation_publish_failed" in caplog.text


def test_a_restore_after_a_hide_makes_the_message_count_again() -> None:
    world = _World()
    world.chats.unread = 3
    message = world.message()
    world.run(message, HIDE)
    world.commit()
    world.realtime.published.clear()

    assert world.run(message, HIDE, restores=True, case_id=None)
    world.commit()

    stored = world.messages.moderation[message.id]
    assert (stored.status, stored.hidden_at, stored.moderation_case_id) == (
        MessageStatus.SENT,
        None,
        None,
    )
    unread = [body for _, body in world.frames() if body["type"] == "unread_changed"]
    assert len(unread) == 2 and all(body["unread_count"] == 3 for body in unread)
    assert all(body["type"] == "unread_changed" for _, body in world.frames())
