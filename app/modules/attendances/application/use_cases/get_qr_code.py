from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.attendances.application.dto import QrCodeDto
from app.modules.attendances.application.operations.load_attendance_event_operation import (
    load_attendance_event,
)
from app.modules.attendances.domain.interfaces.integrations import QrTokenSigner
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)
from app.modules.attendances.domain.rules.windows import qr_state, qr_valid_from, qr_valid_to


class GetQrCodeUseCase:
    """`attendances_get_qr_code` (BRQ-06 S1 step 1, S1 step 3, R1, R2, 4.7, 4.9).

    Organizer only. The token is derived from the event id and the state row's `qr_key_version`
    with the server key on every call; it is never stored or logged. The window and its state
    come from the live event times and one clock read. Both counters exclude the Organizer:
    participant records (author record left out) and going participants. Read only.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        signer: QrTokenSigner,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._signer = signer
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> QrCodeDto:
        now = self._clock()
        event = await load_attendance_event(self._events, self._states, event_id, user_id)
        start_at, end_at = event.facts.start_at, event.facts.end_at
        return QrCodeDto(
            token=self._signer.sign(event_id, event.state.qr_key_version),
            valid_from=qr_valid_from(start_at),
            valid_to=qr_valid_to(end_at),
            state=qr_state(now, start_at=start_at, end_at=end_at),
            participant_records_count=await self._records.count_active(
                event_id, include_author=False
            ),
            participants_count=await self._memberships.count_joined(event_id),
        )
