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
