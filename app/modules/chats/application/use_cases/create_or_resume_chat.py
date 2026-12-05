import logging
from datetime import datetime
from uuid import uuid4

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.outbox import EventOutbox
from app.modules.chats.application.dto import (
    ChatPublishOutcome,
    ChatStateRealtime,
    PublishedEvent,
)
from app.modules.chats.application.operations.apply_cancellation_operation import (
    apply_cancellation,
)
from app.modules.chats.application.operations.queue_chat_state_frames_operation import (
    queue_chat_state_frames,
)
from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.enums import ChatState
from app.modules.chats.domain.events import chat_created_event
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_state import (
    FROZEN_EVENT_STATES,
    compute_read_only_at,
    freeze,
    resume,
)

logger = logging.getLogger(__name__)


class CreateOrResumeChatUseCase:
    """`events.event.published` → create the chat once per event, or unfreeze it on a resume
    unless `read_only_at` has passed (BRQ-09 R1; BRQ-13 A6; AD-16 T1, T7; chats.md §3).

    Deliveries of different events are not ordered against each other, so a new chat starts from
    the event as it is now (`EventReader`): its current end, its cancellation and its freeze are
    applied in the creating transaction (Decision D-CHT-7). The payload is the fallback when the
    reader has no event.

    Writes, under the event lock: the chat row (inserted, or locked), its `event_cancelled` system message, the
    `chats.chat.created` outbox row. A resume sends `chat_state_changed` to the members after the
    commit; a new chat has no member with a view of it yet (Decision D-CHT-61).
    """

    def __init__(
        self,
        chats: ChatRepository,
        events: EventReader,
        outbox: EventOutbox,
        *,
        clock: Clock = utc_now,
        state_frames: ChatStateRealtime | None = None,
    ) -> None:
        self._chats = chats
        self._events = events
        self._outbox = outbox
        self._clock = clock
        self._state_frames = state_frames

    async def execute(self, published: PublishedEvent) -> ChatPublishOutcome:
        await self._chats.lock_event(published.event_id)
        now = self._clock()
        chat = await self._chats.get_by_event(published.event_id, for_update=True)
        if chat is None:
            return await self._create(published, now)
        if not published.is_resume:
            return ChatPublishOutcome.UNCHANGED
        facts = await self._events.get_event(published.event_id)
        if facts is not None and facts.state in FROZEN_EVENT_STATES:
            logger.info("chat_resume_skipped reason=event_%s chat_id=%s", facts.state, chat.id)
            return ChatPublishOutcome.UNCHANGED
        resumed = resume(chat, now)
        if resumed is None:
            return ChatPublishOutcome.UNCHANGED
        await self._chats.update_lifecycle(resumed)
        await queue_chat_state_frames(chat, resumed, self._state_frames)
        return ChatPublishOutcome.RESUMED

    async def _create(self, published: PublishedEvent, now: datetime) -> ChatPublishOutcome:
        facts = await self._events.get_event(published.event_id)
        end_at = published.end_at if facts is None else facts.end_at
        chat = Chat(
            id=uuid4(),
            event_id=published.event_id,
            organizer_id=published.organizer_id,
            state=ChatState.OPEN,
            event_end_at=end_at,
            cancelled_at=None,
            read_only_at=compute_read_only_at(end_at, None),
            frozen_at=None,
            read_only_since=None,
            deleted_at=None,
            created_at=published.published_at,
        )
        if not await self._chats.create(chat):
            return ChatPublishOutcome.UNCHANGED  # created by a concurrent delivery
        await self._outbox.emit(chat_created_event(chat))
        if facts is None:
            return ChatPublishOutcome.CREATED
        if facts.state in FROZEN_EVENT_STATES:
            frozen = freeze(chat, now)
            if frozen is not None:
                await self._chats.update_lifecycle(frozen)
                chat = frozen
        if facts.cancelled_at is not None:
            await apply_cancellation(self._chats, chat, facts.cancelled_at, now)
        return ChatPublishOutcome.CREATED
