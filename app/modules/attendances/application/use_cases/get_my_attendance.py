from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.modules.attendances.application.dto import MyAttendanceDto, RecordInfoDto
from app.modules.attendances.domain.exceptions import EventNotFoundError
from app.modules.attendances.domain.interfaces.repositories import AttendanceRecordRepository
from app.modules.attendances.domain.rules.windows import qr_valid_from, qr_valid_to

# States in which only the Organizer sees the event.
_ORGANIZER_ONLY_STATES = frozenset({"draft", "under_review"})


class GetMyAttendanceUseCase:
    """`attendances_get_my_attendance` (BRQ-06 S1 step 3, R2, R4). Only the caller's own record
    and the QR window of the live event times. Read only.

    EVENT_NOT_FOUND when the event does not exist or the caller may not see it: for anyone but
    the Organizer, a draft or under-review event and an event whose Organizer blocked the caller
    (BRQ-05 A4); a Private Event when the caller has no record and no relation to it. A
    cancelled or frozen event still answers: the record, if any, stays the caller's.
    """

    def __init__(
        self,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        blocks: BlockReader,
    ) -> None:
        self._records = records
        self._events = events
        self._memberships = memberships
        self._blocks = blocks

    async def execute(self, user_id: UUID, event_id: UUID) -> MyAttendanceDto:
        event = await self._events.get_event(event_id)
        if event is None:
            raise EventNotFoundError
        record = await self._records.get_active(event_id, user_id)
        if event.organizer_id != user_id:
            if event.state in _ORGANIZER_ONLY_STATES:
                raise EventNotFoundError
            if await self._blocks.has_blocked(event.organizer_id, user_id):
                raise EventNotFoundError
            if event.type == "private" and record is None:
                relation = await self._memberships.get_viewer_relation(event_id, user_id)
                if relation is ViewerRelation.NONE:
                    raise EventNotFoundError
        return MyAttendanceDto(
            event_id=event_id,
            record=None
            if record is None
            else RecordInfoDto(methods=record.methods, recorded_at=record.created_at),
            qr_valid_from=qr_valid_from(event.start_at),
            qr_valid_to=qr_valid_to(event.end_at),
        )
