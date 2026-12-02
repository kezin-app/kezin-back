from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.invitations.application.dto import CreateLinkCommand, PrivateLinkDto
from app.modules.invitations.application.mappers.private_link_mapper import private_link_dto
from app.modules.invitations.application.operations.load_managed_event_operation import (
    load_managed_event,
)
from app.modules.invitations.domain.enums import PrivateLinkStatus
from app.modules.invitations.domain.exceptions import PrivateLinkNotFoundError
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork
from app.modules.invitations.domain.rules.link_limits import (
    ensure_event_invitable,
    validate_expiry,
)


class RegeneratePrivateLinkUseCase:
    """`invitations_regenerate_private_link` (BRQ-07 S3 step 4, AC6, AC14, AC15; Q-INVITATIONS-6).

    The active link becomes `replaced` and a new one takes the limits of the body (none when
    absent) with zero uses, so the old token stops working at once. The old row is ended before the
    new one is inserted, so the partial unique index holds at every point.
    """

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

    async def execute(
        self, event_id: UUID, user_id: UUID, command: CreateLinkCommand
    ) -> PrivateLinkDto:
        now = self._clock()
        event = await load_managed_event(self._events, event_id, user_id)
        ensure_event_invitable(event_state=event.state, event_start_at=event.start_at, now=now)
        validate_expiry(expires_at=command.expires_at, event_start_at=event.start_at, now=now)
        old = await self._links.get_active_by_event(event_id, for_update=True)
        if old is None:
            raise PrivateLinkNotFoundError
        await self._links.end(old.id, status=PrivateLinkStatus.REPLACED, ended_at=now)
        link = await self._links.create(
            event_id=event_id,
            created_by=user_id,
            expires_at=command.expires_at,
            max_uses=command.max_uses,
            now=now,
        )
        await self._links.end(
            old.id, status=PrivateLinkStatus.REPLACED, ended_at=now, replaced_by_id=link.id
        )
        await self._unit_of_work.commit()
        return private_link_dto(
            link, token=self._codec.encode(link.id), event_start_at=event.start_at
        )
