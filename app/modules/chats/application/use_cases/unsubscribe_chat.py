import logging
from uuid import UUID

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.domain.interfaces.stores import ChatSocketRegistryStore

logger = logging.getLogger(__name__)


class UnsubscribeChatUseCase:
    """The `unsubscribe` frame (chats.yaml `ChatSocketUnsubscribeFrame`): the socket no longer
    counts as present in the chat. The contract has no answer frame, and leaving a chat the
    socket never subscribed to is not an error (Decision D-CHT-44). A Redis failure is logged:
    the entry lapses with the idle window."""

    def __init__(self, registry: ChatSocketRegistryStore) -> None:
        self._registry = registry

    async def execute(self, user_id: UUID, chat_id: UUID, connection_id: UUID) -> None:
        try:
            await self._registry.remove_presence(chat_id, user_id, connection_id)
        except DependencyUnavailableError:
            logger.warning(
                "chat_presence_remove_failed dependency=redis chat_id=%s user_id=%s",
                chat_id,
                user_id,
            )
