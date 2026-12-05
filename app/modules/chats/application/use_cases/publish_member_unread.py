import logging
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import AfterCommit
from app.modules.chats.application.mappers.chat_message_mapper import unread_changed_frame
from app.modules.chats.domain.enums import ChatState
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame
from app.modules.chats.domain.rules.chat_view import reports_unread

logger = logging.getLogger(__name__)


class PublishMemberUnreadUseCase:
    """`participations.participation.joined` → `unread_changed` to the new member, so the new
    chat entry of My events shows its count (chats.md §6.2; BRQ-09 R8, AC12; BRQ-08 R7;
    Decision D-CHT-57).

    Reads only, on the worker's session: the chat of the event, the current membership (a
    delivery that finds the user gone again sends nothing), then the count by the formula of
    chats.md §2 (blocked authors excluded; 0 for a chat that does not count unread, as
    `ChatUnreadReader` answers). After the commit the frame goes to the user's channel; a user
    without a live socket hears nothing. A Redis failure is logged.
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

    async def execute(self, event_id: UUID, user_id: UUID) -> bool:
        """True when a frame was queued."""
        chat = await self._chats.get_by_event(event_id)
        if chat is None or chat.state == ChatState.DELETED:
            return False
        if chat.organizer_id != user_id and not await self._memberships.is_joined(
            event_id, user_id
        ):
            return False
        unread = 0
        if reports_unread(chat):
            marker = await self._chats.get_read_marker(chat.id, user_id)
            unread = await self._chats.count_unread_messages(
                chat.id,
                user_id,
                None if marker is None else marker.last_read_created_at,
                await self._blocks.get_blocked_ids(user_id),
            )
        frame = RealtimeFrame(user_id, unread_changed_frame(chat.id, chat.event_id, unread))

        async def publish() -> None:
            try:
                await self._realtime.publish([frame])
            except DependencyUnavailableError:
                logger.warning("chat_unread_publish_failed dependency=redis chat_id=%s", chat.id)

        self._after_commit(publish)
        return True
