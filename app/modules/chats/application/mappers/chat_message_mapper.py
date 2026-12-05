"""The chats.yaml message shapes, built without I/O.

`to_message_dto` maps a stored message to the `ChatMessage` DTO of history (story 19-4). The send
response is stored as the idempotent answer before the commit, and the frames go to Redis after
it, so both are plain JSON here, field for field the contract schemas; the history response is
the same `ChatUserMessage` shape, built by the API schema from the same `ChatUserMessageDto`.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.modules.chats.application.dto import (
    ChatMessageDto,
    ChatRemovedMessageDto,
    ChatSystemMessageDto,
    ChatUserMessageDto,
    ReadMarkerDto,
)
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.rules.message_history import renders_as_removed


def utc_text(moment: datetime) -> str:
    """One text form for every chats time on the wire: UTC with a `Z` suffix, as the API schemas
    serialize it, so the send answer, the frames and history agree byte for byte (Decision
    D-CHT-63)."""
    text = moment.astimezone(UTC).isoformat()
    return text.removesuffix("+00:00") + "Z"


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
        "created_at": utc_text(message.created_at),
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


def read_marker_body(marker: ReadMarkerDto) -> dict[str, Any]:
    """`ChatReadMarkerResponse` (BRQ-09 R8, AC11)."""
    return {
        "chat_id": str(marker.chat_id),
        "last_read_message_id": str(marker.last_read_message_id),
        "unread_count": marker.unread_count,
    }


def read_marker_updated_frame(request_id: UUID, marker: ReadMarkerDto) -> dict[str, Any]:
    """`ChatSocketReadMarkerUpdatedFrame`: the answer to a `mark_read` frame."""
    return {
        "type": "read_marker_updated",
        "request_id": str(request_id),
        "marker": read_marker_body(marker),
    }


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


def message_removed_frame(chat_id: UUID, message_id: UUID, visibility: str) -> dict[str, Any]:
    """`ChatSocketMessageRemovedFrame`: render as removed, or drop a message hidden at triage
    (BRQ-09 S2 step 3, A11, AC10)."""
    return {
        "type": "message_removed",
        "chat_id": str(chat_id),
        "message_id": str(message_id),
        "visibility": visibility,
    }


def membership_revoked_frame(chat_id: UUID) -> dict[str, Any]:
    """`ChatSocketMembershipRevokedFrame`: the user left or was removed from the event; the socket
    drops the subscription (BRQ-09 A2, AC4)."""
    return {"type": "membership_revoked", "chat_id": str(chat_id)}


def socket_close_frame(code: int) -> dict[str, Any]:
    """The internal `socket_close` frame: every socket of the user closes with `code`; it never
    reaches the client (Decision D-CHT-55)."""
    return {"type": "socket_close", "code": code}
