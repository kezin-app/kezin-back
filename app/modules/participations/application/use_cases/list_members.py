from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.people import PersonReader
from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import build_pagination_meta
from app.modules.participations.application.dto import MemberItemDto, MemberPageDto
from app.modules.participations.application.operations.sort_going_operation import (
    check_sort_key,
    page_of,
    sort_going,
)
from app.modules.participations.domain.enums import ParticipationStatus
from app.modules.participations.domain.exceptions import (
    EventNotFoundError,
    ParticipantListMembersOnlyError,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.join_rules import PRIVATE

# States in which only the Organizer sees the event.
_ORGANIZER_ONLY_STATES = frozenset({"draft", "under_review"})


class ListMembersUseCase:
    """`participations_list_members` (BRQ-05 S6, A11, R11, R12, AC13).

    The Organizer and going participants only; anyone else gets PARTICIPANT_LIST_MEMBERS_ONLY,
    except that an event the caller may not see (organizer-only state, the Organizer blocked the
    caller, a Private Event without a join right) is EVENT_NOT_FOUND. The Organizer is always the
    first item of the list; participants follow in the requested order (joined_at or
    display_name). Display name and avatar only; blocked users are not filtered (D-15). Read only.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        events: EventReader,
        blocks: BlockReader,
        join_rights: EventJoinRightReader,
        people: PersonReader,
    ) -> None:
        self._participations = participations
        self._events = events
        self._blocks = blocks
        self._join_rights = join_rights
        self._people = people

    async def execute(
        self, user_id: UUID, event_id: UUID, request: BaseListRequest
    ) -> MemberPageDto:
        event = await self._events.get_event(event_id)
        if event is None:
            raise EventNotFoundError
        if event.organizer_id != user_id:
            await self._check_member(user_id, event_id, event.state, event.organizer_id, event.type)
        check_sort_key(request)
        going = await self._participations.list_going(event_id)
        people = await self._people.get_person_refs(
            [event.organizer_id, *(row.user_id for row in going)]
        )
        members = [
            MemberItemDto(person=person, is_organizer=False)
            for _, person in sort_going(going, people, request)
        ]
        organizer = people.get(event.organizer_id)
        if organizer is not None:
            members.insert(0, MemberItemDto(person=organizer, is_organizer=True))
        return MemberPageDto(
            items=tuple(page_of(members, request)),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=len(members)
            ),
        )

    async def _check_member(
        self, user_id: UUID, event_id: UUID, state: str, organizer_id: UUID, event_type: str
    ) -> None:
        if state in _ORGANIZER_ONLY_STATES:
            raise EventNotFoundError
        if await self._blocks.has_blocked(organizer_id, user_id):
            raise EventNotFoundError
        latest = await self._participations.get_latest_participation(event_id, user_id)
        if latest is not None and latest.status is ParticipationStatus.GOING:
            return
        if event_type == PRIVATE:
            right = await self._join_rights.get_join_right(event_id, user_id)
            if not right.granted:
                raise EventNotFoundError
        raise ParticipantListMembersOnlyError
