from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader, EventRefValue
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import pagination_offset
from app.modules.invitations.application.dto import ReceivedInvitationDto, ReceivedPageDto
from app.modules.invitations.domain.interfaces.repositories import InvitationRepository

RECEIVED_SORT_KEYS = ("created_at",)


class ListReceivedInvitationsUseCase:
    """`invitations_list_received` (BRQ-07 S4 step 2, R9, 4.6).

    Delivered invitations in status `sent` for events that have not started, optionally for one
    event. The event start lives in the events module, so the caller's active rows (a small set)
    are read, filtered by the live event and paged here.
    """

    def __init__(
        self,
        invitations: InvitationRepository,
        events: EventReader,
        people: PersonReader,
        clock: Clock = utc_now,
    ) -> None:
        self._invitations = invitations
        self._events = events
        self._people = people
        self._clock = clock

    async def execute(
        self, user_id: UUID, event_id: UUID | None, request: BaseListRequest
    ) -> ReceivedPageDto:
        if request.sort_key not in RECEIVED_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(RECEIVED_SORT_KEYS))
        now = self._clock()
        rows = [
            row
            for row in await self._invitations.list_active_received(user_id)
            if event_id is None or row.event_id == event_id
        ]
        facts = await self._events.get_events([row.event_id for row in rows])
        visible = [
            row for row in rows if row.event_id in facts and facts[row.event_id].start_at > now
        ]
        visible.sort(
            key=lambda row: row.created_at, reverse=request.sorting_method is SortingMethod.DESC
        )
        page = visible[pagination_offset(request) : pagination_offset(request) + request.limit]
        senders = await self._people.get_person_refs({row.sender_id for row in page})
        return ReceivedPageDto(
            items=tuple(
                ReceivedInvitationDto(
                    invitation_id=row.id,
                    event=EventRefValue(
                        event_id=row.event_id,
                        title=facts[row.event_id].title,
                        type=facts[row.event_id].type,
                        state=facts[row.event_id].state,
                        start_at=facts[row.event_id].start_at,
                        end_at=facts[row.event_id].end_at,
                    ),
                    sender=senders[row.sender_id],
                    created_at=row.created_at,
                )
                for row in page
                if row.sender_id in senders
            ),
            page=request.page_number,
            limit=request.limit,
            total_items=len(visible),
        )
