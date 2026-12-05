import asyncio
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.chats.application.dto import ChatViewDto
from app.modules.chats.application.use_cases.get_chat import GetChatUseCase
from app.modules.chats.domain.entities import Chat, ChatReadMarker
from app.modules.chats.domain.enums import (
    ChatMemberRole,
    ChatState,
    ChatWriteBlockReason,
)
from app.modules.chats.domain.exceptions import ChatMembersOnlyError, ChatNotFoundError
from tests.chats.fakes import (
    NOW,
    FakeBlocks,
    FakeEventReader,
    FakeMembership,
    InMemoryChatRepository,
    make_chat,
    make_facts,
)


@dataclass
class _World:
    chats: InMemoryChatRepository
    events: FakeEventReader
    memberships: FakeMembership
    blocks: FakeBlocks

    def use_case(self) -> GetChatUseCase:
        return GetChatUseCase(self.chats, self.events, self.memberships, self.blocks)

    def get(self, user_id: UUID, chat_id: UUID) -> ChatViewDto:
        return asyncio.run(self.use_case().execute(user_id, chat_id))


def _world(chat: Chat, *, going: tuple[UUID, ...] = ()) -> _World:
    chats = InMemoryChatRepository()
    chats.add(chat)
    return _World(
        chats=chats,
        events=FakeEventReader(
            {
                chat.event_id: make_facts(
                    chat.event_id, organizer_id=chat.organizer_id, title="Board games night"
                )
            }
        ),
        memberships=FakeMembership(going={(chat.event_id, user) for user in going}),
        blocks=FakeBlocks(),
    )


def test_the_organizer_sees_an_open_chat_with_a_composer() -> None:
    chat = make_chat()
    world = _world(chat)
    world.chats.unread = 3

    view = world.get(chat.organizer_id, chat.id)

    assert view.chat_id == chat.id
    assert view.event.event_id == chat.event_id
    assert view.event.title == "Board games night"
    assert view.state == ChatState.OPEN
    assert view.read_only_at == chat.read_only_at
    assert view.my_role == ChatMemberRole.ORGANIZER
    assert view.composer.can_write
    assert view.composer.block_reason is None
    assert view.composer.max_length == 2000
    assert not view.organizer_blocked
    assert view.unread_count == 3
    assert view.last_read_message_id is None


def test_a_going_participant_reads_unread_after_the_marker_without_blocked_authors() -> None:
    chat, me, blocked = make_chat(), uuid4(), uuid4()
    world = _world(chat, going=(me,))
    world.blocks.pairs = {(me, blocked), (blocked, me)}
    marker = ChatReadMarker(
        chat_id=chat.id,
        user_id=me,
        last_read_message_id=uuid4(),
        last_read_created_at=NOW - timedelta(minutes=3),
        updated_at=NOW,
    )
    world.chats.markers[(chat.id, me)] = marker
    world.chats.unread = 2

    view = world.get(me, chat.id)

    assert view.my_role == ChatMemberRole.PARTICIPANT
    assert view.unread_count == 2
    assert view.last_read_message_id == marker.last_read_message_id
    [query] = world.chats.unread_queries
    assert (query.chat_id, query.user_id) == (chat.id, me)
    assert query.after == marker.last_read_created_at
    assert query.excluded_author_ids == frozenset({blocked})
    assert not view.organizer_blocked


def test_a_participant_who_blocked_the_organizer_sees_the_banner_flag() -> None:
    chat, me = make_chat(), uuid4()
    world = _world(chat, going=(me,))
    world.blocks.pairs = {(me, chat.organizer_id)}

    view = world.get(me, chat.id)

    assert view.organizer_blocked
    assert world.chats.unread_queries[0].excluded_author_ids == frozenset({chat.organizer_id})


def test_an_organizer_blocked_by_a_participant_is_not_flagged() -> None:
    chat, participant = make_chat(), uuid4()
    world = _world(chat, going=(participant,))
    world.blocks.pairs = {(participant, chat.organizer_id)}

    assert not world.get(chat.organizer_id, chat.id).organizer_blocked


@pytest.mark.parametrize(
    "overrides",
    [
        {"state": ChatState.READ_ONLY, "read_only_since": NOW - timedelta(hours=1)},
        {"frozen_at": NOW - timedelta(hours=1)},
    ],
    ids=["read_only", "frozen"],
)
def test_a_closed_chat_disables_the_composer_and_reports_no_unread(
    overrides: dict[str, object],
) -> None:
    chat = make_chat(**overrides)
    world = _world(chat)
    world.chats.unread = 5

    view = world.get(chat.organizer_id, chat.id)

    assert view.state == ChatState.READ_ONLY
    assert not view.composer.can_write
    assert view.composer.block_reason == ChatWriteBlockReason.CHAT_CLOSED
    assert view.unread_count == 0
    assert world.chats.unread_queries == []


def test_a_user_who_is_not_going_gets_members_only_before_the_event_is_read() -> None:
    chat = make_chat()
    world = _world(chat)
    world.events.events.clear()

    with pytest.raises(ChatMembersOnlyError):
        world.get(uuid4(), chat.id)


def test_an_unknown_chat_is_not_found() -> None:
    world = _world(make_chat())

    with pytest.raises(ChatNotFoundError):
        world.get(uuid4(), uuid4())


def test_a_deleted_chat_is_not_found_even_for_the_organizer() -> None:
    chat = make_chat(state=ChatState.DELETED, deleted_at=NOW)
    world = _world(chat)

    with pytest.raises(ChatNotFoundError):
        world.get(chat.organizer_id, chat.id)


def test_a_chat_whose_event_is_gone_is_not_found() -> None:
    chat = make_chat()
    world = _world(chat)
    world.events.events.clear()

    with pytest.raises(ChatNotFoundError):
        world.get(chat.organizer_id, chat.id)
