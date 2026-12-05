import logging
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import AfterCommit
from app.modules.chats.application.mappers.chat_message_mapper import unread_changed_frame
from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame

logger = logging.getLogger(__name__)


class PublishBlockerUnreadUseCase:
    """`blocks.block.created` and `blocks.block.removed` → `unread_changed` to the blocker for the
    chats they share with the blocked user (chats.md §6.2; BRQ-09 R4, AC12; BRQ-11 R6;
    Decision D-CHT-59).

    Reads only, on the worker's session. The shared chats whose count can change are the chats
    that hold a sent user message of the blocked user, still count unread (open, not frozen)
    and have the blocker as a member now (Organizer or going participant). Their counts are read
    in one query with the blocks as they are now, so a block and an unblock use the same path
    and a redelivery sends the current count. The blocked user never hears of it (BRQ-11 R6).
    After the commit the frames go to the blocker's channel; a Redis failure is logged.
    """

    def __init__(
        self,
        chats: ChatRepository,
        memberships: EventMembershipReader,
        blocks: BlockReader,
        realtime: ChatRealtimeStore,
        after_commit: AfterCommit,
    ) -> None:
        self._chats = chats
        self._memberships = memberships
        self._blocks = blocks
        self._realtime = realtime
        self._after_commit = after_commit

    async def execute(self, blocker_id: UUID, blocked_id: UUID) -> int:
        """The number of frames queued."""
        if blocker_id == blocked_id:
            return 0
        shared = await self._shared_chats(blocker_id, blocked_id)
        if not shared:
            return 0
        counts = await self._chats.count_unread_by_chat(
            blocker_id, [chat.id for chat in shared], await self._blocks.get_blocked_ids(blocker_id)
        )
        frames = [
            RealtimeFrame(
                blocker_id, unread_changed_frame(chat.id, chat.event_id, counts.get(chat.id, 0))
            )
            for chat in shared
        ]

        async def publish() -> None:
            try:
                await self._realtime.publish(frames)
            except DependencyUnavailableError:
                logger.warning(
                    "chat_unread_publish_failed dependency=redis user_id=%s chats=%s",
                    blocker_id,
                    len(frames),
                )

        self._after_commit(publish)
        return len(frames)

    async def _shared_chats(self, blocker_id: UUID, blocked_id: UUID) -> list[Chat]:
        """The candidates come from one query, their membership from one batch read."""
        candidates = await self._chats.list_open_chats_with_author_messages(blocked_id)
        joined = [chat.event_id for chat in candidates if chat.organizer_id != blocker_id]
        relations = await self._memberships.get_user_relations(blocker_id, joined) if joined else {}
        return [
            chat
            for chat in candidates
            if chat.organizer_id == blocker_id
            or (
                (relation := relations.get(chat.event_id)) is not None
                and relation.relation == ViewerRelation.GOING
            )
        ]
