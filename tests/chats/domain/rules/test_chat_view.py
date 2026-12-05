from datetime import timedelta

from app.modules.chats.domain.enums import ChatState, ChatWriteBlockReason
from app.modules.chats.domain.rules.chat_view import (
    composer_block_reason,
    is_writable,
    reports_unread,
    served_state,
)
from tests.chats.fakes import NOW, make_chat


def test_an_open_chat_is_writable_and_reports_unread() -> None:
    chat = make_chat()

    assert is_writable(chat)
    assert served_state(chat) == ChatState.OPEN
    assert composer_block_reason(chat) is None
    assert reports_unread(chat)


def test_a_read_only_chat_is_closed_and_reports_no_unread() -> None:
    chat = make_chat(state=ChatState.READ_ONLY, read_only_since=NOW - timedelta(hours=1))

    assert not is_writable(chat)
    assert served_state(chat) == ChatState.READ_ONLY
    assert composer_block_reason(chat) == ChatWriteBlockReason.CHAT_CLOSED
    assert not reports_unread(chat)


def test_a_frozen_open_chat_is_served_read_only_and_closed() -> None:
    chat = make_chat(frozen_at=NOW - timedelta(minutes=5))

    assert not is_writable(chat)
    assert served_state(chat) == ChatState.READ_ONLY
    assert composer_block_reason(chat) == ChatWriteBlockReason.CHAT_CLOSED
    assert not reports_unread(chat)
