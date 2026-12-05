"""Freeze, end change, cancellation and deletion (BRQ-09 R3, A3, 4.6; BRQ-13 A6; AD-16 T4-T8)."""

import asyncio
from datetime import timedelta
from typing import Any
from uuid import uuid4

from app.modules.chats.application.use_cases.cancel_chat import CancelChatUseCase
from app.modules.chats.application.use_cases.delete_chat import DeleteChatUseCase
from app.modules.chats.application.use_cases.freeze_chat import FreezeChatUseCase
from app.modules.chats.application.use_cases.update_chat_end import UpdateChatEndUseCase
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus, SystemEvent
from tests.chats.fakes import NOW, FakeEventReader, InMemoryChatRepository, make_chat, make_facts


def _repository_with_chat(**overrides: Any) -> tuple[InMemoryChatRepository, Chat]:
    chat = make_chat(**overrides)
    return InMemoryChatRepository({chat.event_id: chat}), chat


def test_freeze_skips_a_missing_chat_and_a_stale_delivery() -> None:
    chats, chat = _repository_with_chat()
    events = FakeEventReader({chat.event_id: make_facts(chat.event_id, state="published")})

    assert asyncio.run(FreezeChatUseCase(chats, events).execute(uuid4(), NOW)) is False
    assert asyncio.run(FreezeChatUseCase(chats, events).execute(chat.event_id, NOW)) is False
    assert chats.chats[chat.event_id].frozen_at is None

    events.events[chat.event_id] = make_facts(chat.event_id, state="hidden")
    assert asyncio.run(FreezeChatUseCase(chats, events).execute(chat.event_id, NOW)) is True
    assert asyncio.run(FreezeChatUseCase(chats, events).execute(chat.event_id, NOW)) is False
    assert chats.chats[chat.event_id].state == ChatState.READ_ONLY


def test_a_late_freeze_of_a_cancelled_or_completed_event_is_skipped() -> None:
    for state in ("cancelled", "completed"):
        chats, chat = _repository_with_chat()
        events = FakeEventReader({chat.event_id: make_facts(chat.event_id, state=state)})

        assert asyncio.run(FreezeChatUseCase(chats, events).execute(chat.event_id, NOW)) is False
        assert chats.chats[chat.event_id].state == ChatState.OPEN


def test_an_end_change_moves_read_only_at() -> None:
    chats, chat = _repository_with_chat()
    new_end = chat.event_end_at + timedelta(hours=2)
    use_case = UpdateChatEndUseCase(chats, clock=lambda: NOW)

    assert asyncio.run(use_case.execute(chat.event_id, new_end)) is True
    assert asyncio.run(use_case.execute(chat.event_id, new_end)) is False
    assert asyncio.run(use_case.execute(uuid4(), new_end)) is False
    assert chats.chats[chat.event_id].read_only_at == new_end + timedelta(days=7)


def test_a_cancellation_adds_one_system_message_after_the_last_message() -> None:
    chats, chat = _repository_with_chat()
    later = NOW + timedelta(seconds=5)  # a message stored with a time ahead of this clock
    chats.messages.append(
        ChatMessage(
            id=uuid4(),
            chat_id=chat.id,
            kind=MessageKind.USER,
            author_id=uuid4(),
            system_event=None,
            text="See you",
            contains_link=False,
            client_message_id=None,
            status=MessageStatus.SENT,
            created_at=later,
        )
    )
    use_case = CancelChatUseCase(chats, clock=lambda: NOW)

    assert asyncio.run(use_case.execute(chat.event_id, NOW)) is True
    assert asyncio.run(use_case.execute(chat.event_id, NOW)) is False
    assert asyncio.run(use_case.execute(uuid4(), NOW)) is False

    system = [m for m in chats.messages if m.kind == MessageKind.SYSTEM]
    assert len(system) == 1
    assert system[0].system_event == SystemEvent.EVENT_CANCELLED
    assert (system[0].author_id, system[0].text) == (None, None)
    assert system[0].created_at == later + timedelta(microseconds=1)
    assert chats.chats[chat.event_id].read_only_at == NOW + timedelta(hours=48)


def test_deletion_marks_the_chat_deleted_and_removes_its_content_once() -> None:
    chats, chat = _repository_with_chat()

    assert asyncio.run(DeleteChatUseCase(chats).execute(chat.event_id, NOW)) is True
    assert asyncio.run(DeleteChatUseCase(chats).execute(chat.event_id, NOW)) is False
    assert asyncio.run(DeleteChatUseCase(chats).execute(uuid4(), NOW)) is False

    assert chats.chats[chat.event_id].state == ChatState.DELETED
    assert chats.content_deleted == [chat.id]
