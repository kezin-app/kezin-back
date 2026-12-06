import logging
from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventReader

logger = logging.getLogger(__name__)


async def read_event_facts(events: EventReader, event_id: UUID) -> EventFacts | None:
    """The event the notification names, for its title (payloads carry ids, not texts). None
    when the event is gone: the reaction then creates nothing."""
    facts = await events.get_event(event_id)
    if facts is None:
        logger.info("notification_event_missing event_id=%s", event_id)
    return facts
