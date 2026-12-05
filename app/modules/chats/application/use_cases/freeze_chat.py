import logging
from datetime import datetime
from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.rules.chat_state import FROZEN_EVENT_STATES, freeze

logger = logging.getLogger(__name__)


class FreezeChatUseCase:
    """`events.event.hidden`, or `events.event.unpublished` from published → the chat is
    read-only with `frozen_at` while the event is not published (BRQ-13 A6; AD-16 T5, T6).

    Deliveries of different events are not ordered against each other, so a freeze that arrives
    after the event left the frozen states (published again, cancelled, completed) is stale and
    skipped (Decision D-CHT-7). Writes: the chat row only, under the event lock.
    """

    def __init__(self, chats: ChatRepository, events: EventReader) -> None:
        self._chats = chats
        self._events = events

    async def execute(self, event_id: UUID, frozen_at: datetime) -> bool:
        await self._chats.lock_event(event_id)
        chat = await self._chats.get_by_event(event_id, for_update=True)
        if chat is None:
            logger.info("chat_freeze_skipped reason=no_chat event_id=%s", event_id)
            return False
        facts = await self._events.get_event(event_id)
        if facts is not None and facts.state not in FROZEN_EVENT_STATES:
            logger.info("chat_freeze_skipped reason=event_%s event_id=%s", facts.state, event_id)
            return False
        frozen = freeze(chat, frozen_at)
        if frozen is None:
            return False
        await self._chats.update_lifecycle(frozen)
        return True
