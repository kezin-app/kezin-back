from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.participations.application.dto import JoinRequestItemDto, JoinRequestPageDto
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository

SORT_KEY = "requested_at"


class ListJoinRequestsUseCase:
    """`participations_list_join_requests` (BRQ-05 S2 step 2, R3, R11, AC2; BRQ-02 R4).

    Organizer only. Undecided pending requests in request order (the only sort key is
    `requested_at`); an approved-while-full request is in the Waitlist instead. Names and avatars
    only: nothing says whether a requester is under the reliability restriction. A person missing
    from `PersonReader` is dropped from the page without failing it. Read only.
    """

    def __init__(
        self, participations: ParticipationRepository, events: EventReader, people: PersonReader
    ) -> None:
        self._participations = participations
        self._events = events
        self._people = people

    async def execute(
        self, user_id: UUID, event_id: UUID, request: BaseListRequest
    ) -> JoinRequestPageDto:
        await load_organized_event(self._events, event_id, user_id)
        if request.sort_key != SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [SORT_KEY])
        rows = await self._participations.list_open_requests(
            event_id,
            ascending=request.sorting_method == SortingMethod.ASC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._participations.count_open_requests(event_id)
        people = await self._people.get_person_refs([row.user_id for row in rows])
        return JoinRequestPageDto(
            items=tuple(
                JoinRequestItemDto(
                    participation_id=row.id,
                    person=people[row.user_id],
                    requested_at=row.requested_at or row.created_at,
                )
                for row in rows
                if row.user_id in people
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
