import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import ChatViewDto, SocketLimits
from app.modules.chats.application.operations.build_chat_view_operation import build_chat_view
from app.modules.chats.application.operations.resolve_chat_role_operation import (
    resolve_chat_role,
)
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.interfaces.stores import ChatSocketRegistryStore
from app.modules.chats.domain.rules.chat_view import require_served_chat
from app.modules.chats.domain.rules.socket_session import socket_live_until

logger = logging.getLogger(__name__)


class SubscribeChatUseCase:
    """The `subscribe` frame (chats.yaml `ChatSocketSubscribeFrame`; BRQ-09 S1, A2, AC4).

    Membership is checked as `chats_get_chat` does (`CHAT_NOT_FOUND`, `CHAT_MEMBERS_ONLY`) and
    the answer is the same chat view. Then the socket counts as present in the chat, so the
    member is not offline for N9 (D-CHT-3). A Redis failure of the presence write is logged: the
    subscription still works in this process, and the member gets N9 meanwhile. One clock
    reading; read only, no transaction.
    """

    def __init__(
        self,
        chats: ChatRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        blocks: BlockReader,
        registry: ChatSocketRegistryStore,
        limits: SocketLimits,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._chats = chats
        self._events = events
        self._memberships = memberships
        self._blocks = blocks
        self._registry = registry
        self._limits = limits
        self._clock = clock

    async def execute(self, user_id: UUID, chat_id: UUID, connection_id: UUID) -> ChatViewDto:
        now = self._clock()
        chat = require_served_chat(await self._chats.get_chat(chat_id))
        role = await resolve_chat_role(chat, user_id, self._memberships)
        view = await build_chat_view(
            chat, user_id, role, chats=self._chats, events=self._events, blocks=self._blocks
        )
        try:
            await self._registry.refresh_socket(
                user_id,
                connection_id,
                [chat.id],
                now=now,
                live_until=socket_live_until(now, self._limits.idle_close),
            )
        except DependencyUnavailableError:
            logger.warning(
                "chat_presence_write_failed dependency=redis chat_id=%s user_id=%s",
                chat.id,
                user_id,
            )
        return view
