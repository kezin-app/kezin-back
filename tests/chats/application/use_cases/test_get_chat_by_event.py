import asyncio
from uuid import uuid4

import pytest

from app.modules.chats.application.use_cases.get_chat_by_event import GetChatByEventUseCase
from app.modules.chats.domain.enums import ChatMemberRole, ChatState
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


def _use_case(
    chats: InMemoryChatRepository, events: FakeEventReader, memberships: FakeMembership
) -> GetChatByEventUseCase:
    return GetChatByEventUseCase(chats, events, memberships, FakeBlocks())


def test_the_chat_of_the_event_is_served_to_a_going_participant() -> None:
    chat, me = make_chat(), uuid4()
    chats = InMemoryChatRepository()
    chats.add(make_chat())  # another event's chat
    chats.add(chat)
    events = FakeEventReader(
        {
            chat.event_id: make_facts(
                chat.event_id, organizer_id=chat.organizer_id, title="Board games night"
            )
        }
    )
    memberships = FakeMembership(going={(chat.event_id, me)})

    view = asyncio.run(_use_case(chats, events, memberships).execute(me, chat.event_id))

    assert view.chat_id == chat.id
    assert view.event.event_id == chat.event_id
    assert view.my_role == ChatMemberRole.PARTICIPANT


def test_an_event_without_a_chat_is_not_found() -> None:
    use_case = _use_case(InMemoryChatRepository(), FakeEventReader(), FakeMembership())

    with pytest.raises(ChatNotFoundError):
        asyncio.run(use_case.execute(uuid4(), uuid4()))


def test_the_deleted_chat_of_an_event_is_not_found() -> None:
    chat = make_chat(state=ChatState.DELETED, deleted_at=NOW)
    chats = InMemoryChatRepository()
    chats.add(chat)

    with pytest.raises(ChatNotFoundError):
        asyncio.run(
            _use_case(chats, FakeEventReader(), FakeMembership()).execute(
                chat.organizer_id, chat.event_id
            )
        )


def test_a_waitlisted_or_pending_user_gets_members_only() -> None:
    chat = make_chat()
    chats = InMemoryChatRepository()
    chats.add(chat)

    with pytest.raises(ChatMembersOnlyError):
        asyncio.run(
            _use_case(chats, FakeEventReader(), FakeMembership()).execute(uuid4(), chat.event_id)
        )
