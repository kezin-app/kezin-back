from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository
from app.modules.invitations.domain.rules.private_link_validity import FROZEN_EVENT_STATES


class ExpireLinksAtStartUseCase:
    """Job `invitations.expire_links_at_start` (BRQ-07 R11, AC15, A3; BRQ-04 S3).

    Fire-time check: the event's current start must equal the scheduled one, else a newer request
    exists and this run does nothing. A frozen event's link is not changed (it stays unusable
    through the live check). The active link becomes `expired` with `event_started`.
    """

    def __init__(
        self, events: EventReader, links: PrivateLinkRepository, clock: Clock = utc_now
    ) -> None:
        self._events = events
        self._links = links
        self._clock = clock

    async def execute(self, event_id: UUID, scheduled_start: datetime) -> bool:
        event = await self._events.get_event(event_id)
        if event is None or event.start_at != scheduled_start:
            return False
        if event.state in FROZEN_EVENT_STATES:
            return False
        link = await self._links.get_active_by_event(event_id, for_update=True)
        if link is None:
            return False
        await self._links.end(
            link.id,
            status=PrivateLinkStatus.EXPIRED,
            ended_at=self._clock(),
            expired_reason=ExpiredReason.EVENT_STARTED,
        )
        return True
