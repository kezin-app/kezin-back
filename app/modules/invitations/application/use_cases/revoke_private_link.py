from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.invitations.application.operations.load_active_link_operation import (
    load_active_link,
)
from app.modules.invitations.application.operations.load_managed_event_operation import (
    load_managed_event,
)
from app.modules.invitations.domain.enums import PrivateLinkStatus
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork


class RevokePrivateLinkUseCase:
    """`invitations_revoke_private_link` (BRQ-07 S3 step 4, R3, AC6, AC14)."""

    def __init__(
        self,
        events: EventReader,
        links: PrivateLinkRepository,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._links = links
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, event_id: UUID, user_id: UUID) -> None:
        now = self._clock()
        event = await load_managed_event(self._events, event_id, user_id)
        link = await load_active_link(self._links, self._unit_of_work, event, now)
        await self._links.end(link.id, status=PrivateLinkStatus.REVOKED, ended_at=now)
        await self._unit_of_work.commit()
