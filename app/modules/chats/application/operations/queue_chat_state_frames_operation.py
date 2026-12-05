import logging
from uuid import UUID

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import ChatStateRealtime
from app.modules.chats.application.mappers.chat_message_mapper import unread_changed_frame
from app.modules.chats.application.mappers.chat_state_frame_mapper import (
    chat_state_changed_frame,
)
from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.enums import ChatState
from app.modules.chats.domain.interfaces.stores import RealtimeFrame
from app.modules.chats.domain.rules.chat_view import reports_unread, served_state

logger = logging.getLogger(__name__)


async def queue_chat_state_frames(
    before: Chat, after: Chat, deps: ChatStateRealtime | None
) -> None:
    """`chat_state_changed` to the chat's members once the lifecycle change has committed, when
    the served state or `read_only_at` changed (chats.yaml "The chat became read-only or its
    closing time moved"; BRQ-09 R3, A3, AC5; Decision D-CHT-61).

    The members (Organizer and going participants) are read in the caller's transaction; after
    the commit, only members with a live socket get the frame. A chat that stops counting unread
    also sends `unread_changed` 0, as the closing job does (D-CHT-31); a chat that counts unread
    again (resumed, or reopened by a later end) sends each member's count by the formula of
    chats.md §2, read in the same transaction (Decision D-CHT-62). A deleted chat and an
    unchanged one send nothing. The caller holds the chat row lock and owns the transaction.
    """
    if deps is None or after.state == ChatState.DELETED:
        return
    if served_state(before) == served_state(after) and before.read_only_at == after.read_only_at:
        return
    members = sorted(
        {after.organizer_id, *await deps.memberships.list_joined_user_ids(after.event_id)}
    )
    unread: dict[UUID, int] = {}
    if reports_unread(before) and not reports_unread(after):
        unread = dict.fromkeys(members, 0)
    elif reports_unread(after) and not reports_unread(before):
        unread = {member: await _count_unread(after, member, deps) for member in members}

    async def publish() -> None:
        try:
            connected = await deps.realtime.list_connected_user_ids(members)
            frames: list[RealtimeFrame] = []
            for user in members:
                if user not in connected:
                    continue
                frames.append(RealtimeFrame(user, chat_state_changed_frame(after)))
                if user in unread:
                    frames.append(
                        RealtimeFrame(
                            user, unread_changed_frame(after.id, after.event_id, unread[user])
                        )
                    )
            await deps.realtime.publish(frames)
        except DependencyUnavailableError:
            logger.warning("chat_state_publish_failed dependency=redis chat_id=%s", after.id)

    deps.after_commit(publish)


async def _count_unread(chat: Chat, user_id: UUID, deps: ChatStateRealtime) -> int:
    marker = await deps.chats.get_read_marker(chat.id, user_id)
    return await deps.chats.count_unread_messages(
        chat.id,
        user_id,
        None if marker is None else marker.last_read_created_at,
        await deps.blocks.get_blocked_ids(user_id),
    )
