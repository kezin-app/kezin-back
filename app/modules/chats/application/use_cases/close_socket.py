import logging
from collections.abc import Collection
from uuid import UUID

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.domain.interfaces.stores import ChatSocketRegistryStore

logger = logging.getLogger(__name__)


class CloseSocketUseCase:
    """A socket ended for any reason: it leaves the registry and the presence of its chats. A
    Redis failure is logged: the entries lapse with the idle window (D-CHT-41)."""

    def __init__(self, registry: ChatSocketRegistryStore) -> None:
        self._registry = registry

    async def execute(self, user_id: UUID, connection_id: UUID, chat_ids: Collection[UUID]) -> None:
        try:
            await self._registry.unregister_socket(user_id, connection_id, chat_ids)
        except DependencyUnavailableError:
            logger.warning("chat_socket_unregister_failed dependency=redis user_id=%s", user_id)
