"""`ChatsChatMessageReader.snapshot_thread` with doubles (story 19-10; Decision D-19,
D-CHT-38). The thread query itself is tested on PostgreSQL."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.chat_messages import ChatMessageSnapshotItem
from app.modules.chats.domain.entities import ChatMessage
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus
from app.modules.chats.domain.exceptions import ChatMessageNotFoundError
from app.modules.chats.public.chat_message_reader import ChatsChatMessageReader
from tests.chats.fakes import (
    NOW,
    InMemoryChatRepository,
    InMemoryMessageModerationRepository,
    make_chat,
)


def _message(chat_id: UUID, minutes: int, **values: Any) -> ChatMessage:
    message = ChatMessage(
        id=uuid4(),
        chat_id=chat_id,
        kind=MessageKind.USER,
        author_id=uuid4(),
        system_event=None,
        text="Hello",
        contains_link=False,
        client_message_id=None,
        status=MessageStatus.SENT,
        created_at=NOW + timedelta(minutes=minutes),
    )
    return replace(message, **values)


def _reader() -> tuple[
    ChatsChatMessageReader, InMemoryChatRepository, InMemoryMessageModerationRepository
]:
    chats, messages = InMemoryChatRepository(), InMemoryMessageModerationRepository()
    return ChatsChatMessageReader(chats, messages), chats, messages


@pytest.mark.parametrize(
    ("limit", "before", "after"), [(20, 10, 10), (5, 2, 3), (0, 0, 0), (50, 10, 10), (-3, 0, 0)]
)
def test_the_limit_is_split_before_and_after_and_capped_at_twenty(
    limit: int, before: int, after: int
) -> None:
    reader, chats, messages = _reader()
    chat = chats.add(make_chat())
    target = messages.add(_message(chat.id, 0))

    asyncio.run(reader.snapshot_thread(chat.id, target.id, limit))

    assert messages.thread_queries == [(chat.id, target.id, before, after)]


def test_the_snapshot_holds_the_target_and_the_thread_with_a_removed_text_withheld() -> None:
    reader, chats, messages = _reader()
    chat = chats.add(make_chat())
    target = messages.add(_message(chat.id, 0, status=MessageStatus.REMOVED_BY_MODERATOR))
    hidden = _message(chat.id, 1, status=MessageStatus.HIDDEN_PENDING_REVIEW, text="Review me")
    messages.thread = [hidden]

    snapshot = asyncio.run(reader.snapshot_thread(chat.id, target.id, 20))

    assert (snapshot.chat_id, snapshot.event_id) == (chat.id, chat.event_id)
    assert snapshot.target == ChatMessageSnapshotItem(
        message_id=target.id,
        author_id=target.author_id,
        kind="user",
        text=None,
        status="removed_by_moderator",
        created_at=target.created_at,
    )
    assert [(item.message_id, item.text, item.status) for item in snapshot.surrounding] == [
        (hidden.id, "Review me", "hidden_pending_review")
    ]


def test_a_message_of_another_chat_an_unknown_one_and_a_deleted_chat_are_not_found() -> None:
    reader, chats, messages = _reader()
    chat = chats.add(make_chat())
    other = chats.add(make_chat())
    foreign = messages.add(_message(other.id, 0))
    deleted = chats.add(make_chat(state=ChatState.DELETED))
    in_deleted = messages.add(_message(deleted.id, 0))

    for chat_id, message_id in (
        (chat.id, foreign.id),
        (chat.id, uuid4()),
        (deleted.id, in_deleted.id),
        (uuid4(), foreign.id),
    ):
        with pytest.raises(ChatMessageNotFoundError):
            asyncio.run(reader.snapshot_thread(chat_id, message_id, 20))
