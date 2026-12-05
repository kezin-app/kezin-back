from datetime import datetime
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.chats.application.dto import ChatMessagePageDto
from app.modules.chats.application.mappers.chat_message_mapper import to_message_dto
from app.modules.chats.application.operations.resolve_chat_role_operation import (
    resolve_chat_role,
)
from app.modules.chats.domain.interfaces.repositories import (
    ChatMessageRepository,
    ChatRepository,
)
from app.modules.chats.domain.rules.chat_view import require_served_chat
from app.modules.chats.domain.rules.message_history import HISTORY_SORT_KEY


class ListChatMessagesUseCase:
    """`chats_list_messages` (chats.yaml; BRQ-09 S1 step 4, A2, A3, A11, R2, R3, R4, AC4, AC5,
    AC7, AC10, AC12; Q-CHATS-4).

    Order: the only sort key is `created_at` (`INVALID_SORT_KEY`); a missing or deleted chat is
    `CHAT_NOT_FOUND`; membership is checked on every call (`CHAT_MEMBERS_ONLY`) before any
    message is read. History is readable in states open and read_only, frozen included.

    Pages are addressed by the `before_created_at` / `after_created_at` cursors: message times
    are strictly increasing per chat (D-19), so a strict bound on `created_at` never skips or
    repeats a message. `page_number` is an offset inside the cursor window (Decision D-CHT-16).
    Messages hidden at triage are omitted for everyone and messages of users the caller blocked
    are omitted for the caller; removed and system messages are rendered. Authors come from one
    `PersonReader.get_person_refs` call. Read only; no clock.
    """

    def __init__(
        self,
        chats: ChatRepository,
        messages: ChatMessageRepository,
        memberships: EventMembershipReader,
        blocks: BlockReader,
        people: PersonReader,
    ) -> None:
        self._chats = chats
        self._messages = messages
        self._memberships = memberships
        self._blocks = blocks
        self._people = people

    async def execute(
        self,
        user_id: UUID,
        chat_id: UUID,
        request: BaseListRequest,
        *,
        before: datetime | None,
        after: datetime | None,
    ) -> ChatMessagePageDto:
        if request.sort_key != HISTORY_SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [HISTORY_SORT_KEY])
        chat = require_served_chat(await self._chats.get_chat(chat_id))
        await resolve_chat_role(chat, user_id, self._memberships)
        blocked_ids = await self._blocks.get_blocked_ids(user_id)
        rows = await self._messages.list_visible_messages(
            chat.id,
            excluded_author_ids=blocked_ids,
            before=before,
            after=after,
            newest_first=request.sorting_method == SortingMethod.DESC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._messages.count_visible_messages(
            chat.id, excluded_author_ids=blocked_ids, before=before, after=after
        )
        author_ids = {row.author_id for row in rows if row.author_id is not None}
        people = await self._people.get_person_refs(author_ids) if author_ids else {}
        return ChatMessagePageDto(
            items=tuple(
                to_message_dto(row, chat=chat, viewer_id=user_id, people=people) for row in rows
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
