from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.people import PersonReader
from app.common.localization.service import translate
from app.modules.invitations.application.dto import PrivateLinkOpenDto
from app.modules.invitations.application.operations.resolve_private_link_operation import (
    resolve_private_link,
)
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork
from app.modules.invitations.domain.rules.almaty_time import almaty_date


class PreviewPrivateLinkUseCase:
    """`invitations_preview_private_link` (guest; BRQ-07 S5 step 1, R3, R6, R11, A3, AC5, AC6,
    AC10, AC15; BRQ-12 S3 step 2, A9, A11, AC8).

    Title, date, start time, Organizer name and the Private label only: no event id, address,
    coordinates, Meeting Point or participant list. Never counts a use.
    """

    def __init__(
        self,
        events: EventReader,
        people: PersonReader,
        links: PrivateLinkRepository,
        codec: PrivateLinkTokenCodec,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._people = people
        self._links = links
        self._codec = codec
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, token: str) -> PrivateLinkOpenDto:
        resolved = await resolve_private_link(
            token=token,
            codec=self._codec,
            links=self._links,
            events=self._events,
            unit_of_work=self._unit_of_work,
            now=self._clock(),
        )
        event = resolved.event
        if resolved.cancelled:
            return PrivateLinkOpenDto(state="cancelled", title=event.title)
        organizer = (await self._people.get_person_refs([event.organizer_id])).get(
            event.organizer_id
        )
        name = (
            translate("deleted_user")
            if organizer is None or organizer.is_deleted
            else organizer.display_name
        )
        return PrivateLinkOpenDto(
            state="active",
            title=event.title,
            start_date=almaty_date(event.start_at),
            start_at=event.start_at,
            organizer_display_name=name,
        )
