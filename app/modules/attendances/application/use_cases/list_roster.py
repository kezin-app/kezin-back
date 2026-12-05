from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.attendances.application.dto import RosterItemDto, RosterPageDto
from app.modules.attendances.application.operations.load_attendance_event_operation import (
    load_attendance_event,
)
from app.modules.attendances.domain.exceptions import CheckOffNotOpenError
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)
from app.modules.attendances.domain.rules.windows import CheckOffPhase, check_off_phase

ROSTER_SORT_KEYS = ("display_name",)


class ListRosterUseCase:
    """`attendances_list_roster` (BRQ-06 S2 step 1, A7, R3, R11, AC6, AC7, AC14).

    An unknown sort key is INVALID_SORT_KEY before any read. Organizer only (EVENT_NOT_FOUND, NOT_EVENT_ORGANIZER, ATTENDANCE_NOT_AVAILABLE), from the
    start (CHECK_OFF_NOT_OPEN before it, one clock read against the live event times). The
    Organizer's row comes first on page 1: ticked and locked from the start, with method
    `author` once the start job created the record (R11, AC14). Then the participants who are
    going when the list is read (Decision Q-ATTENDANCES-3), joined to their records and sorted
    by `display_name`; waitlisted and pending users are never listed (R3, AC7). From end + 24 h
    every row is read-only (A7, AC6). The going list is bounded by the event's capacity, so it
    is sorted and paged in memory with the person refs users owns. A person `PersonReader` does
    not know is dropped. Read only.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        people: PersonReader,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._people = people
        self._clock = clock

    async def execute(
        self, user_id: UUID, event_id: UUID, request: BaseListRequest
    ) -> RosterPageDto:
        if request.sort_key not in ROSTER_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(ROSTER_SORT_KEYS))
        now = self._clock()
        event = await load_attendance_event(self._events, self._states, event_id, user_id)
        phase = check_off_phase(now, start_at=event.facts.start_at, end_at=event.facts.end_at)
        if phase is CheckOffPhase.BEFORE_START:
            raise CheckOffNotOpenError
        organizer_id = event.facts.organizer_id
        joined = await self._memberships.list_joined_user_ids(event_id)
        going = [uid for uid in dict.fromkeys(joined) if uid != organizer_id]
        records = {record.user_id: record for record in await self._records.list_active(event_id)}
        people = await self._people.get_person_refs([organizer_id, *going])
        editable = phase is CheckOffPhase.MARKING
        participants = [
            RosterItemDto(
                person=people[uid],
                is_organizer=False,
                attended=uid in records,
                locked=False,
                methods=records[uid].methods if uid in records else frozenset(),
                editable=editable,
            )
            for uid in going
            if uid in people
        ]
        participants.sort(key=lambda row: (row.person.display_name.casefold(), row.person.user_id))
        if request.sorting_method == SortingMethod.DESC:
            participants.reverse()
        rows = participants
        organizer = people.get(organizer_id)
        if organizer is not None:
            author = records.get(organizer_id)
            rows = [
                RosterItemDto(
                    person=organizer,
                    is_organizer=True,
                    attended=True,
                    locked=True,
                    methods=author.methods if author is not None else frozenset(),
                    editable=False,
                ),
                *participants,
            ]
        start = pagination_offset(request)
        return RosterPageDto(
            items=tuple(rows[start : start + request.limit]),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=len(rows)
            ),
        )
