from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.common.contracts.people import PersonReader
from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import build_pagination_meta
from app.modules.participations.application.dto import RosterItemDto, RosterPageDto
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.application.operations.sort_going_operation import (
    check_sort_key,
    page_of,
    sort_going,
)
from app.modules.participations.domain.entities import Confirmation
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository

# The roster filter value of a participant without a confirmation row.
NO_CONFIRMATION = "none"


class ListRosterUseCase:
    """`participations_list_roster` (BRQ-05 4.2, S4 step 2, R11).

    Organizer only. Going participants with their confirmation state (no row = `none`),
    optionally filtered by it (`none`, `confirmed`, `reset`). No reliability,
    late withdrawal or join time leaves this use case (BRQ-02 R1, BRQ-05 R9). Read only.
    """

    def __init__(
        self, participations: ParticipationRepository, events: EventReader, people: PersonReader
    ) -> None:
        self._participations = participations
        self._events = events
        self._people = people

    async def execute(
        self,
        user_id: UUID,
        event_id: UUID,
        request: BaseListRequest,
        *,
        confirmation_status: str | None = None,
    ) -> RosterPageDto:
        await load_organized_event(self._events, event_id, user_id)
        check_sort_key(request)
        going = [
            row
            for row in await self._participations.list_going(event_id)
            if confirmation_status is None or _status(row.confirmation) == confirmation_status
        ]
        people = await self._people.get_person_refs([row.user_id for row in going])
        rows = sort_going(going, people, request)
        return RosterPageDto(
            items=tuple(
                RosterItemDto(
                    participation_id=row.participation_id,
                    person=person,
                    confirmation_status=None
                    if row.confirmation is None
                    else row.confirmation.status,
                )
                for row, person in page_of(rows, request)
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=len(rows)
            ),
        )


def _status(confirmation: Confirmation | None) -> str:
    return NO_CONFIRMATION if confirmation is None else confirmation.status.value
