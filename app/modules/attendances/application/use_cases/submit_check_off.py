from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.modules.attendances.application.dto import CheckOffCommand, SummaryDto
from app.modules.attendances.application.operations.apply_attendance_record_operation import (
    RecordMethodCommand,
    apply_attendance_record,
)
from app.modules.attendances.application.operations.load_attendance_event_operation import (
    load_attendance_event,
)
from app.modules.attendances.application.operations.remove_attendance_record_operation import (
    RemoveRecordCommand,
    remove_attendance_record,
)
from app.modules.attendances.application.operations.summarize_attendance_operation import (
    summarize_attendance,
)
from app.modules.attendances.domain.entities import AttendanceRecord
from app.modules.attendances.domain.enums import AttendanceMethod, CorrectionActorKind
from app.modules.attendances.domain.exceptions import (
    AttendanceAuthorRecordLockedError,
    AttendanceNotAvailableError,
    AttendanceQrRemovalConfirmationRequiredError,
    AttendanceUserNotParticipantError,
    CheckOffNotOpenError,
    CheckOffWindowClosedError,
)
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
    UnitOfWork,
)
from app.modules.attendances.domain.rules.windows import CheckOffPhase, check_off_phase


class SubmitCheckOffUseCase:
    """`attendances_submit_check_off` (BRQ-06 S2 step 2, S3 step 1, A3, A7, R1, R3, R4, R5, R11,
    4.7, AC3, AC5, AC6, AC7, AC13).

    Order (one clock read; every refusal comes before the first write, so a refused request
    changes nothing):
    1. `EventReader` and the state row: EVENT_NOT_FOUND, NOT_EVENT_ORGANIZER,
       ATTENDANCE_NOT_AVAILABLE.
    2. The window against the live times: CHECK_OFF_NOT_OPEN before the start,
       CHECK_OFF_WINDOW_CLOSED from end + 24 h (R3, A7, AC6).
    3. The Organizer in either list: ATTENDANCE_AUTHOR_RECORD_LOCKED (R11).
    4. Lock the `attendance_event_states` row (`FOR UPDATE`), the lock the scan and the author
       job take, so the person's record cannot change underneath; a state cancelled meanwhile is
       ATTENDANCE_NOT_AVAILABLE.
    5. The event's active records. A ticked user must be going now, an unticked user going or
       holding a record (a person who scanned, then left, can still be unticked, D-ATT-27):
       ATTENDANCE_USER_NOT_PARTICIPANT otherwise (R3, AC7).
    6. Unticking a record that holds `qr` without
       `confirm_qr_removal`: ATTENDANCE_QR_REMOVAL_CONFIRMATION_REQUIRED (S3 step 1, AC13).
    7. Writes, in user id order: each untick removes the person's whole record (one log row per
       method, `attendances.record.removed`); then each tick creates the record with `checkoff`
       (log row, `attendances.record.created`) or merges `checkoff` into a `qr` record (log row
       only, D-ATT-17; A3, AC3). A tick of a person already holding `checkoff` and an untick of a
       person without a record write nothing, so a resent request changes nothing.
    8. The new summary, read in the same transaction; one commit.

    Every log row has actor kind `organizer` and no reason (Decision D-16).
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID, command: CheckOffCommand) -> SummaryDto:
        now = self._clock()
        event = await load_attendance_event(self._events, self._states, event_id, user_id)
        phase = check_off_phase(now, start_at=event.facts.start_at, end_at=event.facts.end_at)
        if phase is CheckOffPhase.BEFORE_START:
            raise CheckOffNotOpenError
        if phase is CheckOffPhase.CLOSED:
            raise CheckOffWindowClosedError
        listed = {*command.mark_user_ids, *command.unmark_user_ids}
        if user_id in listed:
            raise AttendanceAuthorRecordLockedError
        locked = await self._states.get(event_id, for_update=True)
        if locked is None or locked.cancelled_at is not None:
            raise AttendanceNotAvailableError
        going = set(await self._memberships.list_joined_user_ids(event_id))
        records = {record.user_id: record for record in await self._records.list_active(event_id)}
        if not set(command.mark_user_ids) <= going or not set(command.unmark_user_ids) <= (
            going | records.keys()
        ):
            raise AttendanceUserNotParticipantError
        removals = [records[uid] for uid in sorted(command.unmark_user_ids) if uid in records]
        if not command.confirm_qr_removal and any(
            AttendanceMethod.QR in record.methods for record in removals
        ):
            raise AttendanceQrRemovalConfirmationRequiredError
        await self._remove(removals, user_id, now)
        await self._mark(sorted(command.mark_user_ids), records, event_id, user_id, now)
        summary = await summarize_attendance(
            self._records, self._memberships, event.facts, locked.recording_status, now
        )
        await self._unit_of_work.commit()
        return summary

    async def _remove(
        self, removals: list[AttendanceRecord], organizer_id: UUID, now: datetime
    ) -> None:
        for record in removals:
            await remove_attendance_record(
                self._records,
                self._outbox,
                RemoveRecordCommand(
                    record=record, actor_id=organizer_id, actor_kind=CorrectionActorKind.ORGANIZER
                ),
                now,
            )

    async def _mark(
        self,
        user_ids: list[UUID],
        records: Mapping[UUID, AttendanceRecord],
        event_id: UUID,
        organizer_id: UUID,
        now: datetime,
    ) -> None:
        for marked in user_ids:
            await apply_attendance_record(
                self._records,
                self._outbox,
                RecordMethodCommand(
                    event_id=event_id,
                    user_id=marked,
                    method=AttendanceMethod.CHECKOFF,
                    actor_id=organizer_id,
                    actor_kind=CorrectionActorKind.ORGANIZER,
                ),
                now,
                records,
            )
