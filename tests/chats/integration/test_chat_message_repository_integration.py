"""`SqlAlchemyChatMessageRepository` over PostgreSQL: the visible-message filter, the keyset
bounds and the order of chat history (chats.md §2; BRQ-09 S1 step 4, A11, R4; Q-CHATS-4).

Message times come from `next_message_created_at`, as the writers store them, so a burst at the
same instant still gets strictly increasing times and a walk by `created_at` cursors never skips
or repeats a message."""

import asyncio
import functools
from collections.abc import Callable, Coroutine, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.chats.domain.entities import ChatMessage
from app.modules.chats.domain.enums import MessageKind, MessageStatus, SystemEvent
from app.modules.chats.domain.rules.message_order import next_message_created_at
from app.modules.chats.infrastructure.persistence.sqlalchemy_chat_message_repository import (
    SqlAlchemyChatMessageRepository,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_models import ChatMessageModel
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


async def _chat(maker: SessionMaker) -> UUID:
    chat = make_chat()
    async with maker() as session:
        assert await SqlAlchemyChatRepository(session).create(chat) is True
        await session.commit()
    return chat.id


async def _seed(maker: SessionMaker, chat_id: UUID, rows: Sequence[dict[str, Any]]) -> list[UUID]:
    """Insert `rows` in order; each gets `max(NOW, previous + 1 µs)` unless it names a time."""
    async with maker() as session:
        previous: datetime | None = None
        ids: list[UUID] = []
        for row in rows:
            values = {"kind": "user", "author_id": uuid4(), "text": "hello", **row}
            if values["kind"] == "system":
                values.update(author_id=None, text=None, system_event="event_cancelled")
            created_at = values.pop("created_at", None) or next_message_created_at(previous, NOW)
            model = ChatMessageModel(id=uuid4(), chat_id=chat_id, created_at=created_at, **values)
            session.add(model)
            previous = created_at
            ids.append(model.id)
        await session.commit()
        return ids


async def _list(maker: SessionMaker, chat_id: UUID, **kwargs: Any) -> Sequence[ChatMessage]:
    values: dict[str, Any] = {
        "excluded_author_ids": frozenset(),
        "before": None,
        "after": None,
        "newest_first": True,
        "offset": 0,
        "limit": 50,
    }
    values.update(kwargs)
    async with maker() as session:
        return await SqlAlchemyChatMessageRepository(session).list_visible_messages(
            chat_id, **values
        )


async def _count(maker: SessionMaker, chat_id: UUID, **kwargs: Any) -> int:
    values: dict[str, Any] = {"excluded_author_ids": frozenset(), "before": None, "after": None}
    values.update(kwargs)
    async with maker() as session:
        return await SqlAlchemyChatMessageRepository(session).count_visible_messages(
            chat_id, **values
        )


@_async_test
async def test_walking_back_with_before_cursors_visits_every_message_once(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    chat_id = await _chat(maker)
    # 120 messages written in one instant: times NOW, NOW + 1 µs, ... (D-19).
    ids = await _seed(maker, chat_id, [{} for _ in range(120)])

    seen: list[UUID] = []
    before: datetime | None = None
    while True:
        page = await _list(maker, chat_id, before=before, limit=50)
        if not page:
            break
        seen.extend(message.id for message in page)
        before = page[-1].created_at

    assert seen == list(reversed(ids))
    assert await _count(maker, chat_id) == 120


@_async_test
async def test_catching_up_with_after_cursors_visits_every_newer_message_once_oldest_first(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    chat_id = await _chat(maker)
    ids = await _seed(maker, chat_id, [{} for _ in range(7)])
    (known,) = await _list(maker, chat_id, newest_first=False, limit=1)

    seen: list[UUID] = []
    after = known.created_at
    while page := await _list(maker, chat_id, after=after, newest_first=False, limit=2):
        seen.extend(message.id for message in page)
        after = page[-1].created_at

    assert seen == ids[1:]
    assert await _count(maker, chat_id, after=known.created_at) == 6


@_async_test
async def test_bounds_are_strict_and_combine_into_a_window(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    chat_id = await _chat(maker)
    ids = await _seed(
        maker,
        chat_id,
        [{"created_at": NOW + timedelta(minutes=minute)} for minute in range(5)],
    )

    window = await _list(
        maker,
        chat_id,
        after=NOW + timedelta(minutes=1),
        before=NOW + timedelta(minutes=4),
        newest_first=False,
    )

    assert [message.id for message in window] == ids[2:4]
    assert (
        await _count(
            maker, chat_id, after=NOW + timedelta(minutes=1), before=NOW + timedelta(minutes=4)
        )
        == 2
    )


@_async_test
async def test_offset_and_limit_page_inside_the_window(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    chat_id = await _chat(maker)
    ids = await _seed(maker, chat_id, [{} for _ in range(5)])

    page = await _list(maker, chat_id, offset=2, limit=2)

    assert [message.id for message in page] == [ids[2], ids[1]]


@_async_test
async def test_equal_times_still_give_a_total_order_by_id(
    integration_session_maker: SessionMaker,
) -> None:
    """Writers never store two equal times in one chat (D-19); if a row ever did, the order
    stays total and both directions mirror each other."""
    maker = integration_session_maker
    chat_id = await _chat(maker)
    ids = await _seed(maker, chat_id, [{"created_at": NOW} for _ in range(3)])

    newest_first = [m.id for m in await _list(maker, chat_id, newest_first=True)]
    oldest_first = [m.id for m in await _list(maker, chat_id, newest_first=False)]

    assert sorted(newest_first) == sorted(ids)
    assert oldest_first == list(reversed(newest_first))
    assert newest_first == sorted(ids, reverse=True)


@_async_test
async def test_hidden_and_blocked_authors_are_left_out_and_system_messages_stay(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    chat_id = await _chat(maker)
    blocked, other = uuid4(), uuid4()
    other_chat = await _chat(maker)
    await _seed(maker, other_chat, [{"author_id": other}])
    sent, _hidden, _by_blocked, system, removed = await _seed(
        maker,
        chat_id,
        [
            {"author_id": other},
            {"author_id": other, "status": "hidden_pending_review", "hidden_at": NOW},
            {"author_id": blocked},
            {"kind": "system"},
            {"author_id": other, "status": "removed_by_moderator", "removed_at": NOW},
        ],
    )

    without_blocks = await _list(maker, chat_id, newest_first=False)
    with_blocks = await _list(
        maker, chat_id, newest_first=False, excluded_author_ids=frozenset({blocked})
    )

    assert len(without_blocks) == 4
    assert [message.id for message in with_blocks] == [sent, system, removed]
    assert await _count(maker, chat_id, excluded_author_ids=frozenset({blocked})) == 3
    assert await _count(maker, chat_id) == 4


@_async_test
async def test_rows_map_to_entities_and_a_removed_text_never_leaves_the_database(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    chat_id = await _chat(maker)
    author, client_id = uuid4(), uuid4()
    sent, system, removed = await _seed(
        maker,
        chat_id,
        [
            {
                "author_id": author,
                "text": "see https://example.com",
                "contains_link": True,
                "client_message_id": client_id,
            },
            {"kind": "system"},
            {"author_id": author, "text": "secret", "status": "removed_by_moderator"},
        ],
    )

    first, second, third = await _list(maker, chat_id, newest_first=False)

    assert first == ChatMessage(
        id=sent,
        chat_id=chat_id,
        kind=MessageKind.USER,
        author_id=author,
        system_event=None,
        text="see https://example.com",
        contains_link=True,
        client_message_id=client_id,
        status=MessageStatus.SENT,
        created_at=NOW,
    )
    assert (second.id, second.kind, second.system_event, second.author_id, second.text) == (
        system,
        MessageKind.SYSTEM,
        SystemEvent.EVENT_CANCELLED,
        None,
        None,
    )
    assert (third.id, third.status, third.text) == (
        removed,
        MessageStatus.REMOVED_BY_MODERATOR,
        None,
    )
