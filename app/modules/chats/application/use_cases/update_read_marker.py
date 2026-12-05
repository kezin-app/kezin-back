import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.chats.application.dto import ReadMarkerDto, UpdateReadMarkerCommand
from app.modules.chats.application.mappers.chat_message_mapper import (
    read_marker_updated_frame,
    unread_changed_frame,
)
from app.modules.chats.application.operations.resolve_chat_role_operation import (
    resolve_chat_role,
)
from app.modules.chats.domain.entities import Chat, ChatReadMarker
from app.modules.chats.domain.events import read_marker_moved_event
from app.modules.chats.domain.exceptions import ChatMembersOnlyError, ChatMessageNotFoundError
from app.modules.chats.domain.interfaces.repositories import (
    ChatMessageRepository,
    ChatRepository,
    UnitOfWork,
)
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame
from app.modules.chats.domain.rules.chat_view import reports_unread, require_served_chat
from app.modules.chats.domain.rules.read_marker import moves_forward

logger = logging.getLogger(__name__)


class UpdateReadMarkerUseCase:
    """`chats_update_read_marker` and the socket `mark_read` frame (chats.yaml; BRQ-09 S1, R4,
    R8, AC11, AC12; BRQ-08 R7, AC12).

    Allowed in states open and read_only (a frozen chat included); a deleted chat is
    `CHAT_NOT_FOUND`. One clock reading. Order:
    1. the chat (`CHAT_NOT_FOUND`), membership (`CHAT_MEMBERS_ONLY`), the caller's blocked ids,
       then the message through the history's visibility (`ChatMessageRepository`): not in the
       chat or not shown to the caller is `CHAT_MESSAGE_NOT_FOUND` (Decision D-CHT-25);
    2. the marker moves forward only, in one conditional upsert, so concurrent devices never move
       it back and need no lock; an older or the same message changes nothing (Decision
       D-CHT-26); before that write, an erased account (`AccountReader.filter_erased`) is
       refused with `CHAT_MEMBERS_ONLY` and nothing is written, so a request or socket frame
       that races the erasure never recreates a deleted marker (Decision D-CHT-50);
    3. the unread count of the stored marker (the chats.md §2 formula; 0 for a read-only chat,
       D-CHT-12), `chats.read_marker.moved` when the marker moved, one commit;
    4. after the commit, `unread_changed` to the caller's sockets when the marker moved, and
       `read_marker_updated` for a socket frame. A Redis failure is logged and never fails the
       stored marker (Decision D-CHT-28).
    """

    def __init__(
        self,
        chats: ChatRepository,
        messages: ChatMessageRepository,
        memberships: EventMembershipReader,
        blocks: BlockReader,
        realtime: ChatRealtimeStore,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        accounts: AccountReader,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._chats = chats
        self._messages = messages
        self._memberships = memberships
        self._blocks = blocks
        self._realtime = realtime
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._accounts = accounts
        self._clock = clock

    async def execute(self, user_id: UUID, command: UpdateReadMarkerCommand) -> ReadMarkerDto:
        now = self._clock()
        chat = require_served_chat(await self._chats.get_chat(command.chat_id))
        await resolve_chat_role(chat, user_id, self._memberships)
        blocked_ids = await self._blocks.get_blocked_ids(user_id)
        message = await self._messages.get_visible_message(
            chat.id, command.last_read_message_id, excluded_author_ids=blocked_ids
        )
        if message is None:
            raise ChatMessageNotFoundError()

        current = await self._chats.get_read_marker(chat.id, user_id)
        moved = False
        if moves_forward(current, message):
            if await self._accounts.filter_erased([user_id]):
                raise ChatMembersOnlyError()
            candidate = ChatReadMarker(
                chat_id=chat.id,
                user_id=user_id,
                last_read_message_id=message.id,
                last_read_created_at=message.created_at,
                updated_at=now,
            )
            moved = await self._chats.move_read_marker(candidate)
            current = candidate if moved else await self._chats.get_read_marker(chat.id, user_id)
        if current is None:
            raise InvalidDependencyStateError("chats")

        unread = 0
        if reports_unread(chat):
            unread = await self._chats.count_unread_messages(
                chat.id, user_id, current.last_read_created_at, blocked_ids
            )
        if moved:
            await self._outbox.emit(
                read_marker_moved_event(current, event_id=chat.event_id, unread_count=unread)
            )
        await self._unit_of_work.commit()

        result = ReadMarkerDto(
            chat_id=chat.id,
            last_read_message_id=current.last_read_message_id,
            unread_count=unread,
        )
        await self._publish(chat, user_id, result, moved=moved, request_id=command.request_id)
        return result

    async def _publish(
        self,
        chat: Chat,
        user_id: UUID,
        result: ReadMarkerDto,
        *,
        moved: bool,
        request_id: UUID | None,
    ) -> None:
        """The other devices of the caller follow the count; a socket frame gets its answer
        (chats.yaml `ChatSocketUnreadChangedFrame`, `ChatSocketReadMarkerUpdatedFrame`)."""
        frames: list[RealtimeFrame] = []
        if moved:
            frames.append(
                RealtimeFrame(
                    user_id, unread_changed_frame(chat.id, chat.event_id, result.unread_count)
                )
            )
        if request_id is not None:
            frames.append(RealtimeFrame(user_id, read_marker_updated_frame(request_id, result)))
        if not frames:
            return
        try:
            await self._realtime.publish(frames)
        except DependencyUnavailableError:
            logger.warning(
                "chat_read_marker_publish_failed dependency=redis chat_id=%s user_id=%s",
                chat.id,
                user_id,
            )
