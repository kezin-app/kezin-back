"""`ListChatMessagesUseCase` over fakes: order of checks, the query it sends, and how each stored
message renders (BRQ-09 S1 step 4, A2, A3, A11, R4; Q-CHATS-4). The filters and the keyset
order run on PostgreSQL in `test_chat_message_repository_integration.py`."""

import asyncio
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.chats.application.dto import (
    ChatMessagePageDto,
    ChatRemovedMessageDto,
    ChatSystemMessageDto,
    ChatUserMessageDto,
)
from app.modules.chats.application.use_cases.list_chat_messages import ListChatMessagesUseCase
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus, SystemEvent
from app.modules.chats.domain.exceptions import ChatMembersOnlyError, ChatNotFoundError
from tests.chats.fakes import (
    NOW,
    FakeBlocks,
    FakeMembership,
    FakePeople,
    InMemoryChatMessageRepository,
    InMemoryChatRepository,
    make_chat,
)


def _user_message(chat: Chat, author: UUID, minutes: int, **values: Any) -> ChatMessage:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "chat_id": chat.id,
        "kind": MessageKind.USER,
        "author_id": author,
        "system_event": None,
        "text": "hello https://example.com",
        "contains_link": True,
        "client_message_id": None,
        "status": MessageStatus.SENT,
        "created_at": NOW + timedelta(minutes=minutes),
    }
    fields.update(values)
    return ChatMessage(**fields)


def _system_message(chat: Chat, minutes: int) -> ChatMessage:
    return ChatMessage(
        id=uuid4(),
        chat_id=chat.id,
        kind=MessageKind.SYSTEM,
        author_id=None,
        system_event=SystemEvent.EVENT_CANCELLED,
        text=None,
        contains_link=False,
        client_message_id=None,
        status=MessageStatus.SENT,
        created_at=NOW + timedelta(minutes=minutes),
    )


@dataclass
class _World:
    chat: Chat
    chats: InMemoryChatRepository = field(default_factory=InMemoryChatRepository)
    messages: InMemoryChatMessageRepository = field(default_factory=InMemoryChatMessageRepository)
    memberships: FakeMembership = field(default_factory=FakeMembership)
    blocks: FakeBlocks = field(default_factory=FakeBlocks)
    people: FakePeople = field(default_factory=lambda: FakePeople(answer_unknown=False))

    def __post_init__(self) -> None:
        self.chats.add(self.chat)

    def join(self, user_id: UUID) -> UUID:
        self.memberships.going.add((self.chat.event_id, user_id))
        return user_id

    def list(self, user_id: UUID, chat_id: UUID | None = None, **kwargs: Any) -> ChatMessagePageDto:
        request_values = {
            key: kwargs.pop(key)
            for key in ("page_number", "limit", "sorting_method", "sort_key")
            if key in kwargs
        }
        use_case = ListChatMessagesUseCase(
            self.chats, self.messages, self.memberships, self.blocks, self.people
        )
        return asyncio.run(
            use_case.execute(
                user_id,
                chat_id or self.chat.id,
                BaseListRequest.model_validate(request_values),
                before=kwargs.get("before"),
                after=kwargs.get("after"),
            )
        )


def test_a_member_gets_the_page_with_the_query_built_from_the_request() -> None:
    world = _World(make_chat())
    member = world.join(uuid4())
    blocked = uuid4()
    world.blocks.pairs.add((member, blocked))
    world.messages.total = 120
    before, after = NOW, NOW - timedelta(days=1)

    page = world.list(
        member, page_number=2, limit=50, sorting_method="desc", before=before, after=after
    )

    (query,) = world.messages.queries
    assert query.chat_id == world.chat.id
    assert query.excluded_author_ids == {blocked}
    assert (query.before, query.after) == (before, after)
    assert query.newest_first is True
    assert (query.offset, query.limit) == (50, 50)
    assert page.pagination.model_dump() == {
        "page": 2,
        "limit": 50,
        "total_items": 120,
        "total_pages": 3,
        "has_next": True,
        "has_previous": True,
    }


def test_asc_asks_for_oldest_first_and_the_last_page_has_no_next() -> None:
    world = _World(make_chat())
    world.messages.total = 3

    page = world.list(world.chat.organizer_id, limit=50, sorting_method=SortingMethod.ASC)

    assert world.messages.queries[0].newest_first is False
    assert page.pagination.has_next is False
    assert page.pagination.total_pages == 1


def test_each_stored_message_renders_by_kind_and_status() -> None:
    chat = make_chat()
    world = _World(chat)
    me = world.join(uuid4())
    other = world.join(uuid4())
    world.people.add(chat.organizer_id, "Aigerim")
    world.people.add(me, "Dana")
    world.people.add(other, "Arman")
    organizer_message = _user_message(chat, chat.organizer_id, 1)
    own_message = _user_message(chat, me, 2, text="mine", contains_link=False)
    removed = _user_message(chat, other, 3, status=MessageStatus.REMOVED_BY_MODERATOR, text=None)
    system = _system_message(chat, 4)
    world.messages.page = [organizer_message, own_message, removed, system]
    world.messages.total = 4

    items = world.list(me, sorting_method="asc").items

    assert items[0] == ChatUserMessageDto(
        message_id=organizer_message.id,
        chat_id=chat.id,
        author=world.people.people[chat.organizer_id],
        author_is_organizer=True,
        is_own=False,
        text="hello https://example.com",
        contains_link=True,
        created_at=organizer_message.created_at,
    )
    assert isinstance(items[1], ChatUserMessageDto)
    assert (items[1].is_own, items[1].author_is_organizer, items[1].text) == (True, False, "mine")
    assert items[2] == ChatRemovedMessageDto(
        message_id=removed.id,
        chat_id=chat.id,
        author=world.people.people[other],
        is_own=False,
        created_at=removed.created_at,
    )
    assert items[3] == ChatSystemMessageDto(
        message_id=system.id,
        chat_id=chat.id,
        system_event=SystemEvent.EVENT_CANCELLED,
        created_at=system.created_at,
    )
    assert world.people.calls == [frozenset({chat.organizer_id, me, other})]


def test_a_removed_message_never_carries_its_text_even_if_the_row_had_it() -> None:
    chat = make_chat()
    world = _World(chat)
    author = world.join(uuid4())
    world.messages.page = [
        _user_message(chat, author, 1, status=MessageStatus.REMOVED_BY_MODERATOR, text="secret")
    ]

    (item,) = world.list(chat.organizer_id).items

    assert isinstance(item, ChatRemovedMessageDto)
    assert "secret" not in repr(item)


def test_an_author_people_no_longer_returns_renders_as_deleted_user() -> None:
    chat = make_chat()
    world = _World(chat)
    erased = uuid4()
    world.people.add(chat.organizer_id, "Aigerim", is_deleted=True)
    world.messages.page = [
        _user_message(chat, erased, 1),
        _user_message(chat, chat.organizer_id, 2),
    ]

    first, second = world.list(chat.organizer_id).items

    assert isinstance(first, ChatUserMessageDto)
    assert first.author.user_id == erased
    assert first.author.is_deleted is True
    assert isinstance(second, ChatUserMessageDto)
    assert second.author.is_deleted is True


def test_a_page_of_system_messages_only_reads_no_people() -> None:
    chat = make_chat()
    world = _World(chat)
    world.messages.page = [_system_message(chat, 1)]

    world.list(chat.organizer_id)

    assert world.people.calls == []


@pytest.mark.parametrize("state", [ChatState.READ_ONLY, ChatState.OPEN])
def test_history_is_readable_in_open_read_only_and_frozen_chats(state: ChatState) -> None:
    world = _World(make_chat(state=state, frozen_at=NOW))
    world.messages.page = [_system_message(world.chat, 1)]

    assert len(world.list(world.chat.organizer_id).items) == 1


def test_a_deleted_or_unknown_chat_is_not_found() -> None:
    world = _World(make_chat(state=ChatState.DELETED, deleted_at=NOW))

    with pytest.raises(ChatNotFoundError):
        world.list(world.chat.organizer_id)
    with pytest.raises(ChatNotFoundError):
        world.list(world.chat.organizer_id, chat_id=uuid4())
    assert world.messages.queries == []


def test_a_non_member_gets_members_only_before_any_message_is_read() -> None:
    world = _World(make_chat())

    with pytest.raises(ChatMembersOnlyError):
        world.list(uuid4())
    assert world.messages.queries == []


def test_any_sort_key_but_created_at_is_rejected_before_the_chat_is_read() -> None:
    world = _World(make_chat())

    with pytest.raises(InvalidSortKeyError):
        world.list(uuid4(), chat_id=uuid4(), sort_key="text")
    assert world.messages.queries == []
