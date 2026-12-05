"""`SqlAlchemyChatRepository` over PostgreSQL: one chat per event, the lifecycle write, message
times and the content purge (chats.md §2; BRQ-09 R1, 4.6)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus, SystemEvent
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatReadMarkerModel,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from tests.chats.fakes import NOW, make_chat

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _message(chat_id: UUID, minutes: int, kind: MessageKind = MessageKind.USER) -> ChatMessage:
    user = kind == MessageKind.USER
    return ChatMessage(
        id=uuid4(),
        chat_id=chat_id,
        kind=kind,
        author_id=uuid4() if user else None,
        system_event=None if user else SystemEvent.EVENT_CANCELLED,
        text="Hello" if user else None,
        contains_link=False,
        client_message_id=None,
        status=MessageStatus.SENT,
        created_at=NOW + timedelta(minutes=minutes),
    )


async def _created(maker: SessionMaker, chat: Chat) -> None:
    async with maker() as session:
        assert await SqlAlchemyChatRepository(session).create(chat) is True
        await session.commit()


@_async_test
async def test_create_is_once_per_event_and_get_by_event_reads_it_back(
    integration_session_maker: SessionMaker,
) -> None:
    chat = make_chat()
    await _created(integration_session_maker, chat)

    async with integration_session_maker() as session:
        chats = SqlAlchemyChatRepository(session)
        assert await chats.create(replace(chat, id=uuid4())) is False
        assert await chats.get_by_event(chat.event_id, for_update=True) == chat
        assert await chats.get_by_event(uuid4()) is None
        await session.commit()


@_async_test
async def test_update_lifecycle_writes_state_times_and_freeze(
    integration_session_maker: SessionMaker,
) -> None:
    chat = make_chat()
    await _created(integration_session_maker, chat)
    changed = replace(
        chat,
        state=ChatState.READ_ONLY,
        event_end_at=chat.event_end_at + timedelta(hours=1),
        cancelled_at=NOW,
        read_only_at=NOW + timedelta(hours=48),
        frozen_at=NOW,
        read_only_since=NOW,
    )

    async with integration_session_maker() as session:
        await SqlAlchemyChatRepository(session).update_lifecycle(changed)
        await session.commit()
    async with integration_session_maker() as session:
        assert await SqlAlchemyChatRepository(session).get_by_event(chat.event_id) == changed


@_async_test
async def test_messages_give_the_last_time_and_delete_content_removes_messages_and_markers(
    integration_session_maker: SessionMaker,
) -> None:
    chat, other = make_chat(), make_chat()
    await _created(integration_session_maker, chat)
    await _created(integration_session_maker, other)
    first, last = _message(chat.id, 1), _message(chat.id, 2, MessageKind.SYSTEM)

    async with integration_session_maker() as session:
        chats = SqlAlchemyChatRepository(session)
        assert await chats.get_last_message_created_at(chat.id) is None
        for message in (first, last, _message(other.id, 5)):
            await chats.add_message(message)
        session.add(
            ChatReadMarkerModel(
                chat_id=chat.id,
                user_id=uuid4(),
                last_read_message_id=first.id,
                last_read_created_at=first.created_at,
            )
        )
        await session.commit()

    async with integration_session_maker() as session:
        chats = SqlAlchemyChatRepository(session)
        assert await chats.get_last_message_created_at(chat.id) == last.created_at
        stored = await session.scalar(
            select(ChatMessageModel).where(ChatMessageModel.id == last.id)
        )
        assert stored is not None
        assert (stored.kind, stored.system_event, stored.author_id) == (
            "system",
            "event_cancelled",
            None,
        )
        await chats.delete_content(chat.id)
        await session.commit()

    async with integration_session_maker() as session:
        counts = await session.execute(
            select(ChatMessageModel.chat_id, func.count())
            .where(ChatMessageModel.chat_id.in_([chat.id, other.id]))
            .group_by(ChatMessageModel.chat_id)
        )
        assert {row[0]: row[1] for row in counts} == {other.id: 1}
        markers = await session.scalar(
            select(func.count())
            .select_from(ChatReadMarkerModel)
            .where(ChatReadMarkerModel.chat_id == chat.id)
        )
        assert markers == 0
        assert await SqlAlchemyChatRepository(session).get_by_event(chat.event_id) is not None


@_async_test
async def test_list_open_chats_with_author_messages_finds_the_open_chats_the_author_wrote_in(
    integration_session_maker: SessionMaker,
) -> None:
    from app.modules.chats.domain.rules.chat_state import delete

    author = uuid4()
    written, twice, silent, purged = make_chat(), make_chat(), make_chat(), make_chat()
    frozen = make_chat(state=ChatState.READ_ONLY, frozen_at=NOW, read_only_since=NOW)
    closed = make_chat(state=ChatState.READ_ONLY, read_only_since=NOW)
    for chat in (written, twice, silent, purged, frozen, closed):
        await _created(integration_session_maker, chat)

    async with integration_session_maker() as session:
        chats = SqlAlchemyChatRepository(session)
        authored = ((written, 1), (twice, 2), (twice, 3), (purged, 4), (frozen, 7), (closed, 8))
        for chat, minutes in authored:
            await chats.add_message(replace(_message(chat.id, minutes), author_id=author))
        await chats.add_message(_message(silent.id, 5))
        await chats.add_message(_message(silent.id, 6, MessageKind.SYSTEM))
        deleted = delete(purged, NOW)
        assert deleted is not None
        await chats.update_lifecycle(deleted)
        await session.commit()

    async with integration_session_maker() as session:
        found = await SqlAlchemyChatRepository(session).list_open_chats_with_author_messages(author)
        assert sorted(chat.id for chat in found) == sorted([written.id, twice.id])
        assert (
            await SqlAlchemyChatRepository(session).list_open_chats_with_author_messages(uuid4())
            == []
        )
