"""`ChatsMessageModerationTargetReader` with doubles (story 19-10; BRQ-09 S2 steps 1-2;
Decisions D-CHT-25, D-CHT-39)."""

import asyncio
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID, uuid4

from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus, SystemEvent
from app.modules.chats.public.chat_message_reader import ChatsChatMessageReader
from app.modules.chats.public.message_moderation_target_reader import (
    ChatsMessageModerationTargetReader,
)
from tests.chats.fakes import (
    NOW,
    FakeAccounts,
    FakeBlocks,
    FakeMembership,
    InMemoryChatMessageRepository,
    InMemoryChatRepository,
    InMemoryMessageModerationRepository,
    make_chat,
)


@dataclass
class _World:
    chat: Chat = field(default_factory=make_chat)
    author: UUID = field(default_factory=uuid4)
    viewer: UUID = field(default_factory=uuid4)
    chats: InMemoryChatRepository = field(default_factory=InMemoryChatRepository)
    messages: InMemoryMessageModerationRepository = field(
        default_factory=InMemoryMessageModerationRepository
    )
    history: InMemoryChatMessageRepository = field(default_factory=InMemoryChatMessageRepository)
    memberships: FakeMembership = field(default_factory=FakeMembership)
    blocks: FakeBlocks = field(default_factory=FakeBlocks)
    accounts: FakeAccounts = field(default_factory=FakeAccounts)

    def __post_init__(self) -> None:
        self.chats.add(self.chat)
        self.memberships.going.add((self.chat.event_id, self.viewer))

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
        message = replace(message, **values)
        self.messages.add(message)
        self.history.stored.append(
            replace(message, text=None)
            if message.status == MessageStatus.REMOVED_BY_MODERATOR
            else message
        )
        return message

    def snapshot(
        self, message_id: UUID, viewer_id: UUID | None, target_type: str = "message"
    ) -> ModerationTargetSnapshot | None:
        reader = ChatsMessageModerationTargetReader(
            self.chats,
            self.messages,
            self.history,
            ChatsChatMessageReader(self.chats, self.messages),
            self.memberships,
            self.blocks,
            self.accounts,
        )
        return asyncio.run(reader.snapshot(target_type, message_id, viewer_id))


def test_a_member_gets_the_message_with_its_thread_owned_by_the_author() -> None:
    world = _World()
    message = world.message()

    snapshot = world.snapshot(message.id, world.viewer)

    assert snapshot is not None
    assert (snapshot.target_type, snapshot.target_id, snapshot.owner_user_id) == (
        "message",
        message.id,
        world.author,
    )
    assert (snapshot.title, snapshot.media_ids, snapshot.is_removed) == ("Chat message", (), False)
    assert snapshot.payload["message"]["text"] == "Hello"
    assert snapshot.payload["chat_id"] == str(world.chat.id)
    assert snapshot.payload["surrounding"] == []
    assert world.messages.thread_queries == [(world.chat.id, message.id, 10, 10)]


def test_the_organizer_may_report_and_a_removed_message_is_marked_without_text() -> None:
    world = _World()
    message = world.message(status=MessageStatus.REMOVED_BY_MODERATOR)

    snapshot = world.snapshot(message.id, world.chat.organizer_id)

    assert snapshot is not None
    assert snapshot.is_removed
    assert snapshot.payload["message"]["text"] is None


def test_what_the_viewer_cannot_see_is_no_target() -> None:
    world = _World()
    message = world.message()
    hidden = world.message(status=MessageStatus.HIDDEN_PENDING_REVIEW)
    system = world.message(
        kind=MessageKind.SYSTEM, author_id=None, text=None, system_event=SystemEvent.EVENT_CANCELLED
    )
    world.blocks.pairs.add((world.viewer, world.author))
    blocked = world.message()
    world.blocks.pairs.clear()

    assert world.snapshot(message.id, None) is None
    assert world.snapshot(message.id, uuid4()) is None
    assert world.snapshot(message.id, world.viewer, "event") is None
    assert world.snapshot(uuid4(), world.viewer) is None
    assert world.snapshot(hidden.id, world.viewer) is None
    assert world.snapshot(system.id, world.viewer) is None
    world.blocks.pairs.add((world.viewer, world.author))
    assert world.snapshot(blocked.id, world.viewer) is None


def test_a_message_of_a_deleted_chat_is_no_target() -> None:
    world = _World()
    message = world.message()
    world.chats.chats[world.chat.event_id] = replace(world.chat, state=ChatState.DELETED)

    assert world.snapshot(message.id, world.viewer) is None


def test_a_staff_account_sees_any_user_message_of_a_served_chat_a_hidden_one_included() -> None:
    world = _World()
    moderator, user = uuid4(), uuid4()
    world.accounts.roles.update({moderator: "moderator", user: "user"})
    hidden = world.message(status=MessageStatus.HIDDEN_PENDING_REVIEW, text="Review me")
    system = world.message(
        kind=MessageKind.SYSTEM, author_id=None, text=None, system_event=SystemEvent.EVENT_CANCELLED
    )

    snapshot = world.snapshot(hidden.id, moderator)

    assert snapshot is not None
    assert snapshot.owner_user_id == world.author
    assert snapshot.payload["message"]["text"] == "Review me"
    assert world.snapshot(hidden.id, user) is None
    assert world.snapshot(system.id, moderator) is None
    world.chats.chats[world.chat.event_id] = replace(world.chat, state=ChatState.DELETED)
    assert world.snapshot(hidden.id, moderator) is None
