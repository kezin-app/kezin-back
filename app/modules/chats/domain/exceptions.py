from app.common.exceptions.base import ApplicationError


class ChatNotFoundError(ApplicationError):
    """No chat exists for the event or id, or the chat is deleted (chats.yaml; BRQ-09 R1)."""

    def __init__(self) -> None:
        super().__init__("CHAT_NOT_FOUND")


class ChatMembersOnlyError(ApplicationError):
    """The caller is neither the Organizer nor a going participant (BRQ-09 A2, AC2, AC4)."""

    def __init__(self) -> None:
        super().__init__("CHAT_MEMBERS_ONLY")
