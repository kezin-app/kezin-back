import logging
from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import MessageModerationCommand
from app.modules.chats.application.mappers.chat_message_mapper import (
    message_removed_frame,
    unread_changed_frame,
)
from app.modules.chats.domain.entities import Chat, ChatMessage, MessageModeration
from app.modules.chats.domain.enums import ChatState, MessageStatus
from app.modules.chats.domain.events import message_removed_event
from app.modules.chats.domain.interfaces.repositories import (
    ChatRepository,
    MessageModerationRepository,
)
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame
from app.modules.chats.domain.rules.chat_view import reports_unread
from app.modules.chats.domain.rules.message_moderation import (
    MessageModerationKind,
    removal_visibility,
    status_after_action,
    status_after_restore,
)

logger = logging.getLogger(__name__)

AfterCommit = Callable[[Callable[[], Awaitable[None]]], None]


class ApplyMessageModerationUseCase:
    """The consumer of `reports.moderation_action.applied` (`hide_content`, `remove_content`) and
    `.reverted` (their restore) on a message (chats.md §3, §6.2; BRQ-09 S2 step 3, A11, AC10;
    BRQ-13 A10, R6).

    It runs on the worker's session and never commits. Order: the message row lock; the
    transition rule (a redelivered or stale action changes nothing, Decision D-CHT-35); the
    moderation columns (the text stays in the row); `chats.message.removed` for a hide or a
    removal; the frames, read in the same transaction; after the commit, the frames are
    published through the realtime store (Decision D-CHT-37). Times are the action's
    `occurred_at`, so no clock is read.
    """

    def __init__(
        self,
        chats: ChatRepository,
        messages: MessageModerationRepository,
        memberships: EventMembershipReader,
        blocks: BlockReader,
        realtime: ChatRealtimeStore,
        outbox: EventOutbox,
        after_commit: AfterCommit,
    ) -> None:
        self._chats = chats
        self._messages = messages
        self._memberships = memberships
        self._blocks = blocks
        self._realtime = realtime
        self._outbox = outbox
        self._after_commit = after_commit

    async def execute(self, command: MessageModerationCommand) -> bool:
        """True when the message changed."""
        message = await self._messages.get_message(command.message_id, for_update=True)
        current = await self._messages.get_moderation(command.message_id)
        if message is None or current is None:
            return False
        if command.restores:
            status = status_after_restore(message.kind, message.status, command.action)
        else:
            status = status_after_action(message.kind, message.status, command.action)
        if status is None:
            return False
        chat = await self._chats.get_chat(message.chat_id)
        if chat is None or chat.state == ChatState.DELETED:
            return False

        await self._messages.write_moderation(message.id, _moderation(current, status, command))
        if not command.restores:
            await self._outbox.emit(
                message_removed_event(
                    message,
                    event_id=chat.event_id,
                    case_id=command.case_id,
                    visibility=removal_visibility(status),
                    at=command.at,
                )
            )
        frames = await self._frames(chat, message, status, command)
        self._after_commit(lambda: self._publish(chat.id, message.id, frames))
        return True

    async def _frames(
        self,
        chat: Chat,
        message: ChatMessage,
        status: MessageStatus,
        command: MessageModerationCommand,
    ) -> list[RealtimeFrame]:
        """`message_removed` to the author and to every member who did not block the author (the
        others never saw the message); `unread_changed` to those members when the message
        entered or left the unread count (BRQ-09 R4, R8, AC10, AC12). A restore has no frame of
        its own in chats.yaml: clients see the message again from history."""
        author_id = message.author_id
        if author_id is None:
            return []
        members = {chat.organizer_id, *await self._memberships.list_joined_user_ids(chat.event_id)}
        members.discard(author_id)
        others = sorted(members)
        blocked = await self._blocks.has_blocked_batch([(user, author_id) for user in others])
        recipients = [user for user in others if (user, author_id) not in blocked]
        frames: list[RealtimeFrame] = []
        if not command.restores:
            visibility = removal_visibility(status)
            frames.extend(
                RealtimeFrame(user, message_removed_frame(chat.id, message.id, visibility))
                for user in (author_id, *recipients)
            )
        counted_before = message.status == MessageStatus.SENT
        counted_after = status == MessageStatus.SENT
        if counted_before == counted_after or not reports_unread(chat):
            return frames
        for user in recipients:
            unread = await self._unread_if_affected(chat, message, user)
            if unread is not None:
                frames.append(
                    RealtimeFrame(user, unread_changed_frame(chat.id, chat.event_id, unread))
                )
        return frames

    async def _unread_if_affected(
        self, chat: Chat, message: ChatMessage, user_id: UUID
    ) -> int | None:
        """The member's new unread count (chats.md §2 formula), or None when the message is at or
        before the member's read marker and the count did not change."""
        marker = await self._chats.get_read_marker(chat.id, user_id)
        if marker is not None and marker.last_read_created_at >= message.created_at:
            return None
        return await self._chats.count_unread_messages(
            chat.id,
            user_id,
            None if marker is None else marker.last_read_created_at,
            await self._blocks.get_blocked_ids(user_id),
        )

    async def _publish(
        self, chat_id: UUID, message_id: UUID, frames: Sequence[RealtimeFrame]
    ) -> None:
        """The moderation is committed: a Redis failure only loses the live push, and clients
        re-sync from history."""
        if not frames:
            return
        try:
            await self._realtime.publish(frames)
        except DependencyUnavailableError:
            logger.warning(
                "chat_moderation_publish_failed dependency=redis chat_id=%s message_id=%s",
                chat_id,
                message_id,
            )


def _moderation(
    current: MessageModeration, status: MessageStatus, command: MessageModerationCommand
) -> MessageModeration:
    """A restore clears every moderation column. A hide records the triage time and case; a
    removal keeps the earlier hide time and records its own time and case. No staff id is in
    the event payload, so `removed_by_staff_id` stays empty (Decision D-CHT-36)."""
    if command.restores:
        return MessageModeration(
            status=MessageStatus.SENT,
            hidden_at=None,
            moderation_case_id=None,
            removed_at=None,
            removed_by_staff_id=None,
        )
    case_id = command.case_id or current.moderation_case_id
    if command.action == MessageModerationKind.HIDE:
        return MessageModeration(
            status=status,
            hidden_at=command.at,
            moderation_case_id=case_id,
            removed_at=None,
            removed_by_staff_id=None,
        )
    return MessageModeration(
        status=status,
        hidden_at=current.hidden_at,
        moderation_case_id=case_id,
        removed_at=command.at,
        removed_by_staff_id=None,
    )
