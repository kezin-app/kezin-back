from uuid import UUID

from app.common.contracts.event_membership import EventMembershipReader
from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.enums import ChatMemberRole
from app.modules.chats.domain.exceptions import ChatMembersOnlyError


async def resolve_chat_role(
    chat: Chat, user_id: UUID, memberships: EventMembershipReader
) -> ChatMemberRole:
    """The single membership function of every chat operation and frame (chats-design
    "Membership and access"; BRQ-09 4.2, A2, AC2, AC4).

    The Organizer is `chats.organizer_id`; a participant is a going participant of the event
    (`EventMembershipReader.is_joined`). Anyone else, waitlisted, pending, left or removed users
    included, gets `CHAT_MEMBERS_ONLY`. Checked on every call, never cached.
    """
    if chat.organizer_id == user_id:
        return ChatMemberRole.ORGANIZER
    if await memberships.is_joined(chat.event_id, user_id):
        return ChatMemberRole.PARTICIPANT
    raise ChatMembersOnlyError()
