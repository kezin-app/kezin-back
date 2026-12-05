from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.modules.chats.application.dto import ChatComposerDto, ChatViewDto
from app.modules.chats.application.mappers.event_ref_mapper import to_event_ref
from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.enums import ChatMemberRole
from app.modules.chats.domain.exceptions import ChatNotFoundError
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_view import (
    MAX_MESSAGE_LENGTH,
    composer_block_reason,
    is_writable,
    reports_unread,
    served_state,
)


async def build_chat_view(
    chat: Chat,
    user_id: UUID,
    role: ChatMemberRole,
    *,
    chats: ChatRepository,
    events: EventReader,
    blocks: BlockReader,
) -> ChatViewDto:
    """The chat as seen by `user_id` (chats.yaml `ChatResponse`; BRQ-09 S1, A2, A10, R8).

    Called after `resolve_chat_role`, so nothing about the chat is read for a non-member. An
    event the reader no longer returns is `CHAT_NOT_FOUND` (Decision D-CHT-13). The unread count follows the formula of chats.md §2 (own messages, system,
    hidden and removed messages and authors the caller blocked are never unread) and is 0 for a
    read-only chat. Read only; no clock: the state is the stored one (Decision D-CHT-14).
    """
    facts = await events.get_event(chat.event_id)
    if facts is None:
        raise ChatNotFoundError()
    blocked_ids = await blocks.get_blocked_ids(user_id)
    marker = await chats.get_read_marker(chat.id, user_id)
    unread = 0
    if reports_unread(chat):
        unread = await chats.count_unread_messages(
            chat.id,
            user_id,
            marker.last_read_created_at if marker else None,
            blocked_ids,
        )
    return ChatViewDto(
        chat_id=chat.id,
        event=to_event_ref(facts),
        state=served_state(chat),
        read_only_at=chat.read_only_at,
        my_role=role,
        composer=ChatComposerDto(
            can_write=is_writable(chat),
            block_reason=composer_block_reason(chat),
            max_length=MAX_MESSAGE_LENGTH,
        ),
        organizer_blocked=role == ChatMemberRole.PARTICIPANT and chat.organizer_id in blocked_ids,
        unread_count=unread,
        last_read_message_id=marker.last_read_message_id if marker else None,
    )
