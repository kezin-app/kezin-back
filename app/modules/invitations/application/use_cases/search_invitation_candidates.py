from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import pagination_offset
from app.modules.invitations.application.dto import CandidateDto, CandidatePageDto
from app.modules.invitations.application.operations.load_shareable_event_operation import (
    load_shareable_event,
)
from app.modules.invitations.domain.interfaces.repositories import InvitationRepository

CANDIDATE_SORT_KEYS = ("display_name",)


class SearchInvitationCandidatesUseCase:
    """`invitations_search_candidates` (BRQ-07 S4 step 1, R1, R8, AC16).

    Display name only, through `PersonReader` (best match first): a phone, e-mail or id finds
    nothing. A user who blocked the caller is still listed, so a block never shows (A7). The
    caller never finds themselves.
    """

    def __init__(
        self,
        events: EventReader,
        membership: EventMembershipReader,
        people: PersonReader,
        invitations: InvitationRepository,
    ) -> None:
        self._events = events
        self._membership = membership
        self._people = people
        self._invitations = invitations

    async def execute(
        self, event_id: UUID, user_id: UUID, query: str, request: BaseListRequest
    ) -> CandidatePageDto:
        if request.sort_key not in CANDIDATE_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(CANDIDATE_SORT_KEYS))
        event = await load_shareable_event(self._events, self._membership, event_id, user_id)
        found, total = await self._people.search_by_display_name(
            query, pagination_offset(request), request.limit
        )
        candidates = [person for person in found if person.user_id != user_id]
        joined = frozenset(await self._membership.list_joined_user_ids(event_id))
        invited = await self._invitations.list_invited_recipient_ids(
            event_id=event_id,
            sender_id=user_id,
            recipient_ids=[person.user_id for person in candidates],
        )
        return CandidatePageDto(
            items=tuple(
                CandidateDto(
                    person=person,
                    already_member=person.user_id == event.organizer_id or person.user_id in joined,
                    already_invited=person.user_id in invited,
                )
                for person in candidates
            ),
            page=request.page_number,
            limit=request.limit,
            total_items=total,
        )
