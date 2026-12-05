"""JSON of the chats.yaml message schemas and socket frames, built without I/O.

The send response is stored as the idempotent answer before the commit, and the frames go to
Redis after it, so both are plain JSON here, field for field the contract schemas.
"""

from dataclasses import replace
from typing import Any
from uuid import UUID

from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.modules.chats.application.dto import ChatUserMessageDto


def _image_body(image: MediaImageValue) -> dict[str, Any]:
    return {
        "media_id": str(image.media_id),
        "url": image.url,
        "alt_text": image.alt_text,
        "width": image.width,
        "height": image.height,
    }


def person_ref_body(person: PersonRefValue) -> dict[str, Any]:
    """`PersonRef` of an author who can write: a sending account is never deleted (a deleted
    account has no session), so the raw display name is served."""
    return {
        "user_id": str(person.user_id),
        "display_name": person.display_name,
        "avatar": None if person.avatar is None else _image_body(person.avatar),
        "is_deleted": person.is_deleted,
    }


def chat_user_message_body(message: ChatUserMessageDto) -> dict[str, Any]:
    """`ChatUserMessage` (BRQ-09 S1, A11, R2, 4.2)."""
    return {
        "kind": "user",
        "message_id": str(message.message_id),
        "chat_id": str(message.chat_id),
        "author": person_ref_body(message.author),
        "author_is_organizer": message.author_is_organizer,
        "is_own": message.is_own,
        "text": message.text,
        "contains_link": message.contains_link,
        "created_at": message.created_at.isoformat(),
    }


def send_message_body(client_message_id: UUID, message: ChatUserMessageDto) -> dict[str, Any]:
    """`ChatSendMessageResponse`: the caller's own message."""
    return {
        "client_message_id": str(client_message_id),
        "message": chat_user_message_body(message),
    }


def message_created_frame(message: ChatUserMessageDto, recipient_id: UUID) -> dict[str, Any]:
    """`ChatSocketMessageCreatedFrame` for one recipient; `is_own` is the recipient's view, so the
    author's other devices show an outgoing bubble (BRQ-09 S1, AC1)."""
    seen = replace(message, is_own=recipient_id == message.author.user_id)
    return {
        "type": "message_created",
        "chat_id": str(message.chat_id),
        "message": chat_user_message_body(seen),
    }


def unread_changed_frame(chat_id: UUID, event_id: UUID, unread_count: int) -> dict[str, Any]:
    """`ChatSocketUnreadChangedFrame` (BRQ-09 R8, AC11; BRQ-08 R7)."""
    return {
        "type": "unread_changed",
        "chat_id": str(chat_id),
        "event_id": str(event_id),
        "unread_count": unread_count,
    }
