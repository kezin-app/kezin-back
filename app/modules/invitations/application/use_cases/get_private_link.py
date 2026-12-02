from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.invitations.application.dto import PrivateLinkDto
from app.modules.invitations.application.mappers.private_link_mapper import private_link_dto
from app.modules.invitations.application.operations.load_active_link_operation import (
    load_active_link,
)
from app.modules.invitations.application.operations.load_managed_event_operation import (
    load_managed_event,
)
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork


class GetPrivateLinkUseCase:
    """`invitations_get_private_link` (BRQ-07 S3 step 1, R11, AC14)."""

    def __init__(
        self,
        events: EventReader,
        links: PrivateLinkRepository,
        codec: PrivateLinkTokenCodec,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._links = links
        self._codec = codec
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, event_id: UUID, user_id: UUID) -> PrivateLinkDto:
        now = self._clock()
        event = await load_managed_event(self._events, event_id, user_id)
        link = await load_active_link(self._links, self._unit_of_work, event, now)
        return private_link_dto(
            link, token=self._codec.encode(link.id), event_start_at=event.start_at
        )
