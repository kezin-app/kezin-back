from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.participations.application.dto import WaitlistItemDto, WaitlistPageDto
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository

SORT_KEY = "position"


class ListWaitlistUseCase:
    """`participations_list_waitlist` (BRQ-05 S3, A5, R4, R5, R11).

    Organizer only. Waiting entries in promotion order (approved-while-full entries first, then
    request time) with their position; the only sort key is `position`. Names and avatars only.
    A person missing from `PersonReader` is dropped from the page. Read only.
    """

    def __init__(
        self, participations: ParticipationRepository, events: EventReader, people: PersonReader
    ) -> None:
        self._participations = participations
        self._events = events
        self._people = people

    async def execute(
        self, user_id: UUID, event_id: UUID, request: BaseListRequest
    ) -> WaitlistPageDto:
        await load_organized_event(self._events, event_id, user_id)
        if request.sort_key != SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [SORT_KEY])
        entries = await self._participations.list_waitlist(
            event_id,
            ascending=request.sorting_method == SortingMethod.ASC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._participations.count_waitlist(event_id)
        people = await self._people.get_person_refs([entry.user_id for entry in entries])
        return WaitlistPageDto(
            items=tuple(
                WaitlistItemDto(
                    waitlist_entry_id=entry.id,
                    position=entry.position,
                    person=people[entry.user_id],
                    joined_at=entry.created_at,
                    is_priority=entry.is_priority,
                )
                for entry in entries
                if entry.user_id in people
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
