import logging
from uuid import UUID

from app.common.contracts.event_membership import EventMembershipReader
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import AfterCommit
from app.modules.chats.application.mappers.chat_message_mapper import membership_revoked_frame
from app.modules.chats.domain.enums import ChatState
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.interfaces.stores import (
    ChatRealtimeStore,
    ChatSocketRegistryStore,
    RealtimeFrame,
)

logger = logging.getLogger(__name__)


class RevokeChatMembershipUseCase:
    """`participations.participation.ended` → `membership_revoked` to the user's sockets and the
    user's presence in the chat removed; the read marker and the messages stay (chats.md §6.2;
    BRQ-09 A2, AC4; Decision D-CHT-56).

    Reads only, on the worker's session: the chat of the event, then the current membership. A
    delivery that finds the user a member again (joined again, or the Organizer) is stale and
    sends nothing; a missing or deleted chat sends nothing. After the commit: the frame first,
    so the sockets drop the subscription, then the presence entries of every socket of the user
    in that chat. Redis failures are logged; the presence then lapses with the idle window.
    """

    def __init__(
        self,
        chats: ChatRepository,
        memberships: EventMembershipReader,
        realtime: ChatRealtimeStore,
        registry: ChatSocketRegistryStore,
        after_commit: AfterCommit,
    ) -> None:
        self._chats = chats
        self._memberships = memberships
        self._realtime = realtime
        self._registry = registry
        self._after_commit = after_commit

    async def execute(self, event_id: UUID, user_id: UUID) -> bool:
        """True when the revocation was queued."""
        chat = await self._chats.get_by_event(event_id)
        if chat is None or chat.state == ChatState.DELETED:
            return False
        if chat.organizer_id == user_id or await self._memberships.is_joined(event_id, user_id):
            return False
        chat_id = chat.id

        async def publish() -> None:
            try:
                await self._realtime.publish(
                    [RealtimeFrame(user_id, membership_revoked_frame(chat_id))]
                )
            except DependencyUnavailableError:
                logger.warning(
                    "chat_membership_revoked_publish_failed dependency=redis chat_id=%s", chat_id
                )
            try:
                await self._registry.remove_user_presence(chat_id, user_id)
            except DependencyUnavailableError:
                logger.warning("chat_presence_cleanup_failed dependency=redis chat_id=%s", chat_id)

        self._after_commit(publish)
        return True
