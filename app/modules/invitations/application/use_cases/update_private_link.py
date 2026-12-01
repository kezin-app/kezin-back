from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.invitations.application.dto import PrivateLinkDto, UpdateLinkCommand
from app.modules.invitations.application.mappers.private_link_mapper import private_link_dto
from app.modules.invitations.application.operations.load_active_link_operation import (
    load_active_link,
)
from app.modules.invitations.application.operations.load_managed_event_operation import (
    load_managed_event,
)
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork
from app.modules.invitations.domain.rules.link_limits import validate_expiry, validate_max_uses


class UpdatePrivateLinkUseCase:
    """`invitations_update_private_link` (BRQ-07 S3 step 2, R11, AC6, AC15). A field not named
    in the command keeps its value; `null` clears it."""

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
        self, event_id: UUID, user_id: UUID, command: UpdateLinkCommand
    ) -> PrivateLinkDto:
        now = self._clock()
        event = await load_managed_event(self._events, event_id, user_id)
        link = await load_active_link(self._links, self._unit_of_work, event, now)
        expires_at = command.expires_at if "expires_at" in command.fields else link.expires_at
        max_uses = command.max_uses if "max_uses" in command.fields else link.max_uses
        if "expires_at" in command.fields:
            validate_expiry(expires_at=expires_at, event_start_at=event.start_at, now=now)
        if "max_uses" in command.fields:
            validate_max_uses(max_uses=max_uses, uses_count=link.uses_count)
        updated = await self._links.update_limits(link.id, expires_at=expires_at, max_uses=max_uses)
        await self._unit_of_work.commit()
        return private_link_dto(
            updated, token=self._codec.encode(updated.id), event_start_at=event.start_at
        )
