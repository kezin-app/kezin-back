from enum import StrEnum


class ChatState(StrEnum):
    """Chat states of chats.md §3 (BRQ-09 4.6). A deleted chat is never served."""

    OPEN = "open"
    READ_ONLY = "read_only"
    DELETED = "deleted"


class MessageKind(StrEnum):
    USER = "user"
    SYSTEM = "system"


class SystemEvent(StrEnum):
    EVENT_CANCELLED = "event_cancelled"


class MessageStatus(StrEnum):
    SENT = "sent"
    HIDDEN_PENDING_REVIEW = "hidden_pending_review"
    REMOVED_BY_MODERATOR = "removed_by_moderator"


class ChatMemberRole(StrEnum):
    """The caller's role in an event chat (chats.yaml `ChatMemberRole`; BRQ-09 4.2)."""

    ORGANIZER = "organizer"
    PARTICIPANT = "participant"


class ChatWriteBlockReason(StrEnum):
    """Why the composer is disabled (chats.yaml `ChatWriteBlockReason`; BRQ-09 AC5)."""

    CHAT_CLOSED = "chat_closed"
