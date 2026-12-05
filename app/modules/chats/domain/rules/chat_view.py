"""What a member sees of a chat: the served state, the composer and whether the unread count
is reported (chats.yaml `ChatResponse`, `ChatComposer`; BRQ-09 R3, A3, AC5, AC11; BRQ-13 A6).
"""

from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.enums import ChatState, ChatWriteBlockReason
from app.modules.chats.domain.exceptions import ChatNotFoundError

MAX_MESSAGE_LENGTH = 2000


def require_served_chat(chat: Chat | None) -> Chat:
    """A missing or deleted chat is never served: `CHAT_NOT_FOUND` (chats.yaml `ChatState`)."""
    if chat is None or chat.state == ChatState.DELETED:
        raise ChatNotFoundError()
    return chat


def is_writable(chat: Chat) -> bool:
    """A chat takes messages only while open and not frozen (chats-design "Send" step 2)."""
    return chat.state == ChatState.OPEN and chat.frozen_at is None


def served_state(chat: Chat) -> ChatState:
    """`read_only` for a frozen chat: it is read-only while `frozen_at` is set (chats.md §3;
    Decision D-CHT-11)."""
    return ChatState.OPEN if is_writable(chat) else ChatState.READ_ONLY


def composer_block_reason(chat: Chat) -> ChatWriteBlockReason | None:
    """`chat_closed` for a read-only or frozen chat; no chat-specific restriction exists
    (Q-CHATS-1): a restricted session never reaches the chat."""
    return None if is_writable(chat) else ChatWriteBlockReason.CHAT_CLOSED


def reports_unread(chat: Chat) -> bool:
    """A read-only chat reports 0 unread, as `ChatUnreadReader` does, so the event page and My
    events show the same count (BRQ-09 AC11; chats-design "Unread formula"; Decision D-CHT-12)."""
    return is_writable(chat)
