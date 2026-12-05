"""`ModerationTargetReader` of chats for the type `message` (`_ports.md`; BRQ-09 S2 steps 1-2,
4.2; BRQ-11 S1). Consumer: reports (report target, own-content check and case snapshot)."""

from typing import Final
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.chat_messages import ChatMessageReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.modules.chats.application.mappers.message_snapshot_mapper import thread_snapshot_body
from app.modules.chats.domain.enums import ChatState, MessageKind, MessageStatus
from app.modules.chats.domain.interfaces.repositories import (
    ChatMessageRepository,
    ChatRepository,
    MessageModerationRepository,
)

MESSAGE: Final = "message"
TITLE: Final = "Chat message"
SURROUNDING: Final = 20


class ChatsMessageModerationTargetReader:
    """A message is a target only for a member of its chat (the Organizer or a going
    participant) who sees it in history: not hidden at triage and not by an author the viewer
    blocked (chats.md §2; Decision D-CHT-25). A guest, a non-member, a deleted chat, a system
    message and an unknown id give None. The snapshot holds the message and the 20 messages
    around it (`ChatMessageReader`, Decision D-19); a removed message is a target with
    `is_removed` and no text (Decision D-CHT-39). The owner is the author.
    """

    supported_types: frozenset[str] = frozenset({MESSAGE})

    def __init__(
        self,
        chats: ChatRepository,
        messages: MessageModerationRepository,
        history: ChatMessageRepository,
        thread: ChatMessageReader,
        memberships: EventMembershipReader,
        blocks: BlockReader,
    ) -> None:
        self._chats = chats
        self._messages = messages
        self._history = history
        self._thread = thread
        self._memberships = memberships
        self._blocks = blocks

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        if target_type != MESSAGE or viewer_id is None:
            return None
        stored = await self._messages.get_message(target_id)
        if stored is None or stored.kind != MessageKind.USER:
            return None
        chat = await self._chats.get_chat(stored.chat_id)
        if chat is None or chat.state == ChatState.DELETED:
            return None
        if viewer_id != chat.organizer_id and not await self._memberships.is_joined(
            chat.event_id, viewer_id
        ):
            return None
        message = await self._history.get_visible_message(
            chat.id, target_id, excluded_author_ids=await self._blocks.get_blocked_ids(viewer_id)
        )
        if message is None:
            return None
        snapshot = await self._thread.snapshot_thread(chat.id, message.id, SURROUNDING)
        return ModerationTargetSnapshot(
            target_type=MESSAGE,
            target_id=message.id,
            owner_user_id=message.author_id,
            title=TITLE,
            payload=thread_snapshot_body(snapshot),
            media_ids=(),
            is_removed=message.status == MessageStatus.REMOVED_BY_MODERATOR,
        )
