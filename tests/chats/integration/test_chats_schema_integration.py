"""The chats tables over PostgreSQL: checks, the one-chat-per-event key and the message guards
(`chats.md` §2; BRQ-09 R1, A5)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _chat(**overrides: Any) -> ChatModel:
    values: dict[str, Any] = {
        "event_id": uuid4(),
        "organizer_id": uuid4(),
        "event_end_at": NOW,
        "read_only_at": NOW + timedelta(days=7),
    }
    values.update(overrides)
    return ChatModel(**values)


def _message(chat_id: UUID, **overrides: Any) -> ChatMessageModel:
    values: dict[str, Any] = {
        "chat_id": chat_id,
        "kind": "user",
        "author_id": uuid4(),
        "text": "hello",
    }
    values.update(overrides)
    return ChatMessageModel(**values)


async def _insert_fails(session_maker: SessionMaker, *rows: Any) -> bool:
    async with session_maker() as session:
        session.add_all(rows)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return True
    return False


@_async_test
async def test_a_chat_is_open_by_default_and_one_per_event(
    integration_session_maker: SessionMaker,
) -> None:
    event_id = uuid4()
    async with integration_session_maker() as session:
        chat = _chat(event_id=event_id)
        session.add(chat)
        await session.commit()
        await session.refresh(chat)
        assert chat.state == "open"
        chat_id = chat.id

    assert await _insert_fails(integration_session_maker, _chat(event_id=event_id))
    assert await _insert_fails(integration_session_maker, _chat(state="archived"))
    assert chat_id


@_async_test
async def test_message_checks_and_the_client_message_guard(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        chat = _chat()
        session.add(chat)
        await session.commit()
        chat_id = chat.id
    author, key = uuid4(), uuid4()

    assert not await _insert_fails(
        integration_session_maker, _message(chat_id, author_id=author, client_message_id=key)
    )
    assert await _insert_fails(
        integration_session_maker, _message(chat_id, author_id=author, client_message_id=key)
    )
    assert not await _insert_fails(
        integration_session_maker, _message(chat_id, author_id=uuid4(), client_message_id=key)
    )
    assert await _insert_fails(integration_session_maker, _message(chat_id, text="   "))
    assert await _insert_fails(integration_session_maker, _message(chat_id, text="x" * 2001))
    assert await _insert_fails(integration_session_maker, _message(chat_id, status="gone"))
    assert await _insert_fails(
        integration_session_maker, _message(chat_id, kind="system", author_id=None, text=None)
    )
    assert not await _insert_fails(
        integration_session_maker,
        _message(
            chat_id,
            kind="system",
            author_id=None,
            text=None,
            system_event="event_cancelled",
        ),
    )
