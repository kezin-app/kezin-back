from collections.abc import Mapping
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.modules.chats.application.dto import (
    ChatMessageDto,
    ChatRemovedMessageDto,
    ChatSystemMessageDto,
    ChatUserMessageDto,
)
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.rules.message_history import renders_as_removed


def deleted_person(user_id: UUID) -> PersonRefValue:
    """An author `PersonReader` does not return renders as the localized "Deleted user"
    (BRQ-09 A11; Decision D-CHT-18)."""
    return PersonRefValue(
        user_id=user_id, display_name="", avatar=None, is_deleted=True, is_commercial=False
    )


def to_message_dto(
    message: ChatMessage,
    *,
    chat: Chat,
    viewer_id: UUID,
    people: Mapping[UUID, PersonRefValue],
) -> ChatMessageDto:
    """One history item as seen by `viewer_id` (chats.yaml `ChatMessage`). The `shape` check
    constraint of `chat_messages` gives a system message its event and no author, and a user
    message its author and text."""
    if message.system_event is not None:
        return ChatSystemMessageDto(
            message_id=message.id,
            chat_id=message.chat_id,
            system_event=message.system_event,
            created_at=message.created_at,
        )
    if message.author_id is None:
        raise ValueError(f"chat message {message.id} has neither an author nor a system event")
    author = people.get(message.author_id) or deleted_person(message.author_id)
    is_own = message.author_id == viewer_id
    if renders_as_removed(message) or message.text is None:
        return ChatRemovedMessageDto(
            message_id=message.id,
            chat_id=message.chat_id,
            author=author,
            is_own=is_own,
            created_at=message.created_at,
        )
    return ChatUserMessageDto(
        message_id=message.id,
        chat_id=message.chat_id,
        author=author,
        author_is_organizer=message.author_id == chat.organizer_id,
        is_own=is_own,
        text=message.text,
        contains_link=message.contains_link,
        created_at=message.created_at,
    )
