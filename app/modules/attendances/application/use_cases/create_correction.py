from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.attendances.application.dto import CorrectionCommand, StaffAttendanceDto
from app.modules.attendances.application.operations.apply_attendance_record_operation import (
    RecordMethodCommand,
    apply_attendance_record,
)
from app.modules.attendances.application.operations.load_attendance_event_operation import (
    load_attendance_event,
)
from app.modules.attendances.application.operations.load_staff_attendance_operation import (
    load_staff_attendance,
)
from app.modules.attendances.application.operations.recompute_recording_status_operation import (
    recompute_recording_status,
)
from app.modules.attendances.application.operations.remove_attendance_record_operation import (
    RemoveRecordCommand,
    remove_attendance_record,
)
from app.modules.attendances.domain.entities import AttendanceRecord
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.domain.events import recording_corrected_event
from app.modules.attendances.domain.exceptions import (
    AdminCaseLinkInvalidError,
    AttendanceAuthorRecordLockedError,
    AttendanceCorrectionReasonRequiredError,
    AttendanceCorrectionWindowOpenError,
    AttendanceNotAvailableError,
    AttendanceRecordAlreadyExistsError,
    AttendanceRecordNotFoundError,
    AttendanceUserNotParticipantError,
)
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
    UnitOfWork,
)
from app.modules.attendances.domain.rules.correction_reason import correction_reason
from app.modules.attendances.domain.rules.windows import correction_open

# `<module>.<object>.<verb>` of the audit entry (audits.md).
_AUDIT_ACTIONS = {
    CorrectionAction.ADD: "attendances.record.added",
    CorrectionAction.REMOVE: "attendances.record.removed",
}


class CreateCorrectionUseCase:
    """`admin_attendances_create_correction` (BRQ-13 S7 steps 2-4, R13, A19, A21, A22, AC15,
    AC16, AC17; BRQ-06 S3 step 2, R5, R6, A8, AC8). Roles: super_admin, admin, moderator.

    Order (one clock read; every refusal comes before the first write):
    1. EVENT_NOT_FOUND; ATTENDANCE_NOT_AVAILABLE (not published or completed, cancelled, no
       state; BRQ-06 A9).
    2. ATTENDANCE_CORRECTION_WINDOW_OPEN before end + 24 h or before the evaluation (D-ATT-31).
    3. ATTENDANCE_CORRECTION_REASON_REQUIRED: 5 to 500 characters after trimming (D-ATT-32).
    4. ADMIN_CASE_LINK_INVALID: the case must be an open matter of the participant or the
       Organizer (`OpenMattersReader`, D-ATT-33).
    5. ATTENDANCE_AUTHOR_RECORD_LOCKED for the Organizer (A22).
    6. Lock the `attendance_event_states` row (`FOR UPDATE`).
    7. ATTENDANCE_USER_NOT_PARTICIPANT for a person neither going nor holding a record (BRQ-06
       R3); ATTENDANCE_RECORD_ALREADY_EXISTS for an add, ATTENDANCE_RECORD_NOT_FOUND for a
       removal without a record.
    8. Writes: an add creates the record with `moderator` (log row, `attendances.record.created`,
       D-ATT-2); a removal soft-removes it (one log row per method, `attendances.record.removed`
       with actor_kind `staff`). Log rows carry actor kind moderator, the reason and the case.
    9. The recording status from participant records only (A21, R6), stored, and
       `attendances.recording.corrected` with the confirmations snapshot.
    10. The audit entry, last; one commit. Any failure, the audit write included, rolls the
        whole correction back.
    The answer is the updated tab, read before the commit in the same unit of work.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        people: PersonReader,
        open_matters: OpenMattersReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._people = people
        self._open_matters = open_matters
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, event_id: UUID, command: CorrectionCommand
    ) -> StaffAttendanceDto:
        now = self._clock()
        try:
            await self._correct(principal, event_id, command, now)
            # The tab is read in the same unit of work (the uncommitted writes are visible), so
            # a failed read rolls back instead of answering 500 for a saved correction.
            event = await load_attendance_event(self._events, self._states, event_id, None)
            tab = await load_staff_attendance(
                self._records,
                self._memberships,
                self._people,
                event.facts,
                event.state,
                principal.role,
                now,
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return tab

    async def _correct(
        self, principal: StaffPrincipal, event_id: UUID, command: CorrectionCommand, now: datetime
    ) -> None:
        event = await load_attendance_event(self._events, self._states, event_id, None)
        if not correction_open(
            now, end_at=event.facts.end_at, evaluated=event.state.evaluated_at is not None
        ):
            raise AttendanceCorrectionWindowOpenError
        reason = correction_reason(command.reason)
        if reason is None:
            raise AttendanceCorrectionReasonRequiredError
        organizer_id = event.state.organizer_id
        if command.case_id is not None and not await self._is_linked(
            command.case_id, command.user_id, organizer_id
        ):
            raise AdminCaseLinkInvalidError
        if command.user_id == organizer_id:
            raise AttendanceAuthorRecordLockedError
        locked = await self._states.get(event_id, for_update=True)
        if locked is None or locked.cancelled_at is not None:
            raise AttendanceNotAvailableError
        if locked.evaluated_at is None or locked.confirmations_count is None:
            raise AttendanceCorrectionWindowOpenError
        record = await self._records.get_active(event_id, command.user_id)
        if record is None and command.user_id not in set(
            await self._memberships.list_joined_user_ids(event_id)
        ):
            raise AttendanceUserNotParticipantError
        if command.action is CorrectionAction.ADD:
            if record is not None:
                raise AttendanceRecordAlreadyExistsError
            record_id = await self._add(principal, event_id, command, reason, now)
        else:
            if record is None:
                raise AttendanceRecordNotFoundError
            record_id = await self._remove(principal, record, command, reason, now)
        outcome = await recompute_recording_status(self._records, event_id)
        await self._states.set_recording_status(
            event_id, recording_status=outcome.recording_status, now=now
        )
        await self._outbox.emit(
            recording_corrected_event(
                event_id=event_id,
                organizer_id=organizer_id,
                start_at=event.facts.start_at,
                recording_status=outcome.recording_status,
                participant_user_ids=outcome.participant_user_ids,
                confirmations_count=locked.confirmations_count,
                corrected_at=now,
            )
        )
        await audit_write(
            self._audit,
            self._session,
            principal,
            action=_AUDIT_ACTIONS[command.action],
            module="attendances",
            object_type="attendance_record",
            object_id=record_id,
            case_id=command.case_id,
            reason=reason,
            details={
                "event_id": str(event_id),
                "user_id": str(command.user_id),
                "action": command.action.value,
                "methods": sorted(method.value for method in (record.methods if record else ())),
                "previous_recording_status": locked.recording_status.value,
                "recording_status": outcome.recording_status.value,
            },
        )

    async def _is_linked(self, case_id: UUID, user_id: UUID, organizer_id: UUID) -> bool:
        for person in (user_id, organizer_id):
            matters = await self._open_matters.get_open_matters(person)
            if any(matter.case_id == case_id for matter in matters):
                return True
        return False

    async def _add(
        self,
        principal: StaffPrincipal,
        event_id: UUID,
        command: CorrectionCommand,
        reason: str,
        now: datetime,
    ) -> UUID:
        applied = await apply_attendance_record(
            self._records,
            self._outbox,
            RecordMethodCommand(
                event_id=event_id,
                user_id=command.user_id,
                method=AttendanceMethod.MODERATOR,
                actor_id=principal.user_id,
                actor_kind=CorrectionActorKind.MODERATOR,
                reason=reason,
                case_id=command.case_id,
            ),
            now,
        )
        return applied.record.id

    async def _remove(
        self,
        principal: StaffPrincipal,
        record: AttendanceRecord,
        command: CorrectionCommand,
        reason: str,
        now: datetime,
    ) -> UUID:
        removed = await remove_attendance_record(
            self._records,
            self._outbox,
            RemoveRecordCommand(
                record=record,
                actor_id=principal.user_id,
                actor_kind=CorrectionActorKind.MODERATOR,
                reason=reason,
                case_id=command.case_id,
            ),
            now,
        )
        return removed.id
