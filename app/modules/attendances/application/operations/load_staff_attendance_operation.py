from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.common.authorization.enums import StaffRole
from app.common.contracts.event_facts import EventFacts
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.modules.attendances.application.dto import (
    StaffAttendanceDto,
    StaffCorrectionDto,
    StaffParticipantRowDto,
    StaffRecordDto,
)
from app.modules.attendances.domain.entities import (
    AttendanceEventState,
    AttendanceRecord,
    LoggedCorrection,
)
from app.modules.attendances.domain.enums import (
    CorrectionAction,
    CorrectionActorKind,
    StaffReadOnlyReason,
)
from app.modules.attendances.domain.interfaces.repositories import AttendanceRecordRepository
from app.modules.attendances.domain.rules.windows import correction_open, correction_opens_at

# Roles that may correct records (attendances.admin.yaml; support reads only).
CORRECTING_ROLES = frozenset({StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR})


async def load_staff_attendance(
    records: AttendanceRecordRepository,
    memberships: EventMembershipReader,
    people: PersonReader,
    facts: EventFacts,
    state: AttendanceEventState,
    role: StaffRole,
    now: datetime,
) -> StaffAttendanceDto:
    """The staff Attendance tab (BRQ-13 S7 step 1, A20, A22, AC16; BRQ-06 4.6, 4.7) of an event
    the caller already checked with `load_attendance_event` (its live facts and state row).

    The Organizer's row comes first and is always locked. The participants are the people going
    now, plus anyone who holds an active record or appears in the event's log (a person who left
    after a record keeps their row and history, D-ATT-34), sorted by display name (deleted or unknown people last). Each row has
    the active record and every log row of that person, oldest first. `editable` needs the
    correction window (end + 24 h, evaluated) and a correcting role; inside the window every
    role reads `inside_window` (D-ATT-35)."""
    organizer_id = state.organizer_id
    active = await records.list_active(facts.event_id)
    logs = await records.list_correction_logs(facts.event_id)
    going = await memberships.list_joined_user_ids(facts.event_id)
    author_record = next((r for r in active if r.is_author and r.user_id == organizer_id), None)
    participant_records = {
        r.user_id: r for r in active if not r.is_author and r.user_id != organizer_id
    }
    participant_ids = ({*going, *participant_records, *(log.entry.user_id for log in logs)}) - {
        organizer_id
    }
    people_refs = await people.get_person_refs(
        {
            organizer_id,
            *participant_ids,
            *(log.entry.actor_id for log in logs),
            *(record.created_by for record in active),
        }
    )
    created_by_kinds = _created_by_kinds(logs)
    logs_by_user: dict[UUID, list[LoggedCorrection]] = {}
    for log in logs:
        logs_by_user.setdefault(log.entry.user_id, []).append(log)

    def record_dto(record: AttendanceRecord | None) -> StaffRecordDto | None:
        if record is None:
            return None
        return StaffRecordDto(
            record_id=record.id,
            methods=record.methods,
            created_by=_person(people_refs, record.created_by),
            created_by_kind=_created_by_kind(record, organizer_id, created_by_kinds),
            created_at=record.created_at,
        )

    rows = [
        StaffParticipantRowDto(
            person=_person(people_refs, user_id),
            record=record_dto(participant_records.get(user_id)),
            corrections=tuple(
                StaffCorrectionDto(
                    correction_id=log.id,
                    action=log.entry.action,
                    method=log.entry.method,
                    actor=_person(people_refs, log.entry.actor_id),
                    actor_kind=log.entry.actor_kind,
                    reason=log.entry.reason,
                    case_id=log.entry.case_id,
                    created_at=log.entry.created_at,
                )
                for log in logs_by_user.get(user_id, [])
            ),
        )
        for user_id in participant_ids
    ]
    # A deleted or unknown person shows as "Deleted user": sorted last, never by the hidden name.
    rows.sort(
        key=lambda row: (
            row.person.is_deleted,
            "" if row.person.is_deleted else row.person.display_name.casefold(),
            str(row.person.user_id),
        )
    )
    read_only_reason: StaffReadOnlyReason | None = None
    if not correction_open(now, end_at=facts.end_at, evaluated=state.evaluated_at is not None):
        read_only_reason = StaffReadOnlyReason.INSIDE_WINDOW
    elif role not in CORRECTING_ROLES:
        read_only_reason = StaffReadOnlyReason.ROLE_READ_ONLY
    return StaffAttendanceDto(
        event_id=facts.event_id,
        recording_status=state.recording_status,
        window_closes_at=correction_opens_at(facts.end_at),
        editable=read_only_reason is None,
        read_only_reason=read_only_reason,
        confirmations_count=state.confirmations_count,
        participant_records_count=len(participant_records),
        author=_person(people_refs, organizer_id),
        author_record=record_dto(author_record),
        participants=tuple(rows),
    )


def _person(people: Mapping[UUID, PersonRefValue], user_id: UUID) -> PersonRefValue:
    """A person `PersonReader` does not know is shown as a deleted user, so a row and its history
    are never dropped from the staff view (D-ATT-36)."""
    known = people.get(user_id)
    if known is not None:
        return known
    return PersonRefValue(
        user_id=user_id, display_name="", avatar=None, is_deleted=True, is_commercial=False
    )


def _created_by_kinds(logs: Sequence[LoggedCorrection]) -> dict[UUID, CorrectionActorKind]:
    """The actor kind of the first add of each record: the one that created it."""
    kinds: dict[UUID, CorrectionActorKind] = {}
    for log in logs:
        if log.entry.action is CorrectionAction.ADD:
            kinds.setdefault(log.entry.record_id, log.entry.actor_kind)
    return kinds


def _created_by_kind(
    record: AttendanceRecord, organizer_id: UUID, logged: Mapping[UUID, CorrectionActorKind]
) -> CorrectionActorKind:
    """`system` for the Organizer's automatic record; otherwise the kind of the actor whose add
    created the record; a record without a log row falls back to who created it (D-ATT-37)."""
    if record.is_author:
        return CorrectionActorKind.SYSTEM
    if record.id in logged:
        return logged[record.id]
    if record.created_by == record.user_id:
        return CorrectionActorKind.PARTICIPANT
    if record.created_by == organizer_id:
        return CorrectionActorKind.ORGANIZER
    return CorrectionActorKind.MODERATOR
