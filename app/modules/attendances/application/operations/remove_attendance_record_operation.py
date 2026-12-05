from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.attendances.domain.entities import AttendanceRecord, CorrectionLogEntry
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.domain.events import record_removed_event
from app.modules.attendances.domain.exceptions import AttendanceRecordNotFoundError
from app.modules.attendances.domain.interfaces.repositories import AttendanceRecordRepository
from app.modules.attendances.domain.rules.removal_actor import removal_event_actor_kind

# Stable order of the log rows of one removal (the methods are a set).
_METHOD_ORDER = tuple(AttendanceMethod)


@dataclass(frozen=True, slots=True)
class RemoveRecordCommand:
    record: AttendanceRecord  # the active record, read under the event state row lock
    actor_id: UUID
    actor_kind: CorrectionActorKind  # organizer (check-off) or moderator (story 17-8)
    reason: str | None = None
    case_id: UUID | None = None


async def remove_attendance_record(
    records: AttendanceRecordRepository,
    outbox: EventOutbox,
    command: RemoveRecordCommand,
    now: datetime,
) -> AttendanceRecord:
    """Removes the person's whole record (BRQ-06 S3, BRQ-13 S7 step 3): the row is soft-removed,
    one immutable log row (action remove) is written per method the record held, and
    `attendances.record.removed` is emitted once. The caller holds the event's
    `attendance_event_states` row lock and has already applied its own rules (the author record
    lock, the QR confirmation, the window). A record removed meanwhile (a repeated staff
    removal) is ATTENDANCE_RECORD_NOT_FOUND, and nothing is written. Never commits."""
    removed = await records.remove_record(command.record.id, now=now)
    if removed is None:
        raise AttendanceRecordNotFoundError
    for method in _METHOD_ORDER:
        if method in command.record.methods:
            await records.add_correction_log(
                CorrectionLogEntry(
                    record_id=removed.id,
                    event_id=removed.event_id,
                    user_id=removed.user_id,
                    actor_id=command.actor_id,
                    actor_kind=command.actor_kind,
                    action=CorrectionAction.REMOVE,
                    method=method,
                    created_at=now,
                    reason=command.reason,
                    case_id=command.case_id,
                )
            )
    await outbox.emit(
        record_removed_event(
            record_id=removed.id,
            event_id=removed.event_id,
            user_id=removed.user_id,
            is_author=removed.is_author,
            actor_kind=removal_event_actor_kind(command.actor_kind),
            removed_at=now,
        )
    )
    return removed
