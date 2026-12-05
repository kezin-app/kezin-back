import logging
from collections.abc import Sequence
from typing import Final

from app.common.clock import Clock, utc_now
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.chats.application.dto import ClosedChatDto
from app.modules.chats.application.mappers.chat_message_mapper import unread_changed_frame
from app.modules.chats.application.mappers.chat_state_frame_mapper import (
    chat_state_changed_frame,
)
from app.modules.chats.domain.events import chat_read_only_event
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame

logger = logging.getLogger(__name__)

# Chats closed by one run; the rest are due again at the next minute (Decision D-CHT-30).
CLOSE_BATCH_SIZE: Final = 500


class CloseChatsUseCase:
    """`chats.close_chats` (chats.md §7; BRQ-09 R3, A3, AC5; AD-5, AD-16).

    `execute` runs in the job's transaction and never commits; the worker commits. One clock
    reading. Order: one statement closes the due `open` chats under their row locks, re-reading
    `read_only_at` (a chat whose time moved later stays open); then, per chat, its members and
    `chats.chat.read_only`. `publish` runs after the commit: `chat_state_changed` and
    `unread_changed` (0, a read-only chat counts no unread) to the members with a live socket
    (Decision D-CHT-31). A publish failure is logged and never undoes the closing.
    """

    def __init__(
        self,
        chats: ChatRepository,
        memberships: EventMembershipReader,
        outbox: EventOutbox,
        realtime: ChatRealtimeStore,
        *,
        clock: Clock = utc_now,
        batch_size: int = CLOSE_BATCH_SIZE,
    ) -> None:
        self._chats = chats
        self._memberships = memberships
        self._outbox = outbox
        self._realtime = realtime
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self) -> list[ClosedChatDto]:
        now = self._clock()
        closed: list[ClosedChatDto] = []
        for chat in await self._chats.close_due_chats(now, limit=self._batch_size):
            await self._outbox.emit(chat_read_only_event(chat))
            members = {
                chat.organizer_id,
                *await self._memberships.list_joined_user_ids(chat.event_id),
            }
            closed.append(ClosedChatDto(chat=chat, member_ids=tuple(sorted(members))))
        return closed

    async def publish(self, closed: Sequence[ClosedChatDto]) -> None:
        if not closed:
            return
        try:
            await self._realtime.publish(await self._frames(closed))
        except DependencyUnavailableError:
            logger.warning("chat_state_publish_failed dependency=redis chats=%s", len(closed))
        except Exception:
            logger.exception("chat_state_publish_failed chats=%s", len(closed))

    async def _frames(self, closed: Sequence[ClosedChatDto]) -> list[RealtimeFrame]:
        connected = await self._realtime.list_connected_user_ids(
            {user for item in closed for user in item.member_ids}
        )
        frames: list[RealtimeFrame] = []
        for item in closed:
            chat = item.chat
            for user in item.member_ids:
                if user not in connected:
                    continue
                frames.append(RealtimeFrame(user, chat_state_changed_frame(chat)))
                frames.append(RealtimeFrame(user, unread_changed_frame(chat.id, chat.event_id, 0)))
        return frames
