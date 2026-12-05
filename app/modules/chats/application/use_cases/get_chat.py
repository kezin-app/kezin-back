from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.chats.application.dto import ChatViewDto
from app.modules.chats.application.operations.build_chat_view_operation import build_chat_view
from app.modules.chats.application.operations.resolve_chat_role_operation import (
    resolve_chat_role,
)
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_view import require_served_chat


class GetChatUseCase:
    """`chats_get_chat` (chats.yaml; BRQ-09 S1, A1, A2, A7, A10, R1, R3, AC2, AC4, AC5).

    The chat addressed by id (push N9 deep link), the same view as `chats_get_chat_by_event`.
    Order: a missing or deleted chat is `CHAT_NOT_FOUND`, then membership is checked on every
    call (`CHAT_MEMBERS_ONLY`) before anything else is read. Read only; no transaction is opened.
    """

    def __init__(
        self,
        chats: ChatRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        blocks: BlockReader,
    ) -> None:
        self._chats = chats
        self._events = events
        self._memberships = memberships
        self._blocks = blocks

    async def execute(self, user_id: UUID, chat_id: UUID) -> ChatViewDto:
        chat = require_served_chat(await self._chats.get_chat(chat_id))
        role = await resolve_chat_role(chat, user_id, self._memberships)
        return await build_chat_view(
            chat, user_id, role, chats=self._chats, events=self._events, blocks=self._blocks
        )
