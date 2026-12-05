"""Text rules of a chat message (chats.yaml `ChatSendMessageRequest`, `ChatUserMessage`;
BRQ-09 A5, R2; Q-CHATS-5)."""

import re
from typing import Final

from app.modules.chats.domain.exceptions import ChatMessageInvalidLengthError
from app.modules.chats.domain.rules.chat_view import MAX_MESSAGE_LENGTH

PREVIEW_LENGTH: Final = 60  # `chats.message.sent` preview (Q-CHATS-5)

# A scheme or `www.` link, or a host name with a top-level domain of two or more letters
# ("kezin.kz", "t.me/x"). A false positive only shows the "Check links before opening" hint.
_LINK: Final = re.compile(
    r"(?:https?://|www\.)\S+"
    r"|\b[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.[a-z]{2,24}\b",
    re.IGNORECASE,
)


def normalize_message_text(text: str) -> str:
    """The trimmed text, 1-2 000 characters, else `CHAT_MESSAGE_INVALID_LENGTH` (BRQ-09 A5).
    Inside the text nothing changes: links stay plain text (R2; Decision D-CHT-23)."""
    trimmed = text.strip()
    if not 1 <= len(trimmed) <= MAX_MESSAGE_LENGTH:
        raise ChatMessageInvalidLengthError()
    return trimmed


def contains_link(text: str) -> bool:
    """The text holds a URL; the client shows "Check links before opening" (BRQ-09 R2)."""
    return _LINK.search(text) is not None


def message_preview(text: str) -> str:
    """At most 60 characters of the text for the N9 push, never the author name (Q-CHATS-5)."""
    return text[:PREVIEW_LENGTH]
