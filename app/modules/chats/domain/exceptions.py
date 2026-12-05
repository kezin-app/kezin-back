from datetime import datetime

from app.common.exceptions.base import ApplicationError


class ChatNotFoundError(ApplicationError):
    """No chat exists for the event or id, or the chat is deleted (chats.yaml; BRQ-09 R1)."""

    def __init__(self) -> None:
        super().__init__("CHAT_NOT_FOUND")


class ChatMembersOnlyError(ApplicationError):
    """The caller is neither the Organizer nor a going participant (BRQ-09 A2, AC2, AC4)."""

    def __init__(self) -> None:
        super().__init__("CHAT_MEMBERS_ONLY")


class ChatReadOnlyError(ApplicationError):
    """The chat takes no messages: read-only for time or frozen (BRQ-09 R3, A3, AC5; BRQ-13 A6)."""

    def __init__(self) -> None:
        super().__init__("CHAT_READ_ONLY")


class ChatMessageInvalidLengthError(ApplicationError):
    """The text is blank after trimming or longer than 2 000 characters (BRQ-09 A5)."""

    def __init__(self) -> None:
        super().__init__("CHAT_MESSAGE_INVALID_LENGTH")


class ChatRateLimitedError(ApplicationError):
    """The 11th message in a rolling minute, or any message during the pause (BRQ-09 A6, AC6)."""

    def __init__(self, retry_at: datetime) -> None:
        self.retry_at = retry_at
        super().__init__("CHAT_RATE_LIMITED", {"retry_at": retry_at})


class ChatMessageNotFoundError(ApplicationError):
    """The read marker points to a message that is not in this chat or not visible to the caller
    (chats.md §6; Decision D-CHT-25)."""

    def __init__(self) -> None:
        super().__init__("CHAT_MESSAGE_NOT_FOUND")


class ChatSocketRefusedError(Exception):
    """The chat socket must close with `close_code` (4401, 4403 or 4429; chats.yaml
    `chats_connect_socket`). Not an HTTP error: the socket was already accepted."""

    def __init__(self, close_code: int) -> None:
        self.close_code = close_code
        super().__init__(close_code)
