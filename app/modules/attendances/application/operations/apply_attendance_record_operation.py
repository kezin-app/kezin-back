from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.attendances.domain.entities import AttendanceRecord, CorrectionLogEntry
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.domain.events import record_created_event
from app.modules.attendances.domain.interfaces.repositories import AttendanceRecordRepository

# Stable order of the methods in the event payload (a set in the contract).
_METHOD_ORDER = tuple(AttendanceMethod)


class RecordChange(StrEnum):
    CREATED = "created"  # a new record with the method
    MERGED = "merged"  # the method was added to the person's existing record
    UNCHANGED = "unchanged"  # the existing record already had the method


@dataclass(frozen=True, slots=True)
class AppliedRecord:
    record: AttendanceRecord
    change: RecordChange


@dataclass(frozen=True, slots=True)
class RecordMethodCommand:
    event_id: UUID
    user_id: UUID
    method: AttendanceMethod
    actor_id: UUID  # also the new record's `created_by` (attendances.md §2)
    actor_kind: CorrectionActorKind
    reason: str | None = None  # mandatory for staff (story 17-8), optional for the Organizer
    case_id: UUID | None = None


async def apply_attendance_record(
    records: AttendanceRecordRepository,
    outbox: EventOutbox,
    command: RecordMethodCommand,
    now: datetime,
    known: Mapping[UUID, AttendanceRecord] | None = None,
) -> AppliedRecord:
    """Creates the person's record with `method` or merges `method` into it (BRQ-06 R4, 4.7: one
    record per person per event, its methods a set). The caller holds the event's
    `attendance_event_states` row lock, so the person's record cannot change underneath.

    A new record writes a log row (action add) and emits `attendances.record.created`. A merge
    writes a log row and emits nothing: the record already exists, so analytics must not count a
    second attendance (D-ATT-17). A method already present writes nothing. `known` is the
    caller's already loaded active records by user id (absent means no record), which spares
    one read per person.
    """
    existing = (
        known.get(command.user_id)
        if known is not None
        else await records.get_active(command.event_id, command.user_id)
    )
    if existing is not None and command.method in existing.methods:
        return AppliedRecord(existing, RecordChange.UNCHANGED)
    if existing is None:
        created = await records.insert_record(
            event_id=command.event_id,
            user_id=command.user_id,
            method=command.method,
            created_by=command.actor_id,
            now=now,
        )
        if created is None:
            # Not reachable under the state row lock; the unique guard keeps one record.
            raise RuntimeError("attendance record appeared under the event state lock")
        await records.add_correction_log(_log_entry(command, created.id, now))
        await outbox.emit(
            record_created_event(
                record_id=created.id,
                event_id=created.event_id,
                user_id=created.user_id,
                methods=[method for method in _METHOD_ORDER if method in created.methods],
                is_author=created.is_author,
                created_at=created.created_at,
            )
        )
        return AppliedRecord(created, RecordChange.CREATED)
    merged = await records.add_method(existing.id, method=command.method, now=now)
    await records.add_correction_log(_log_entry(command, merged.id, now))
    return AppliedRecord(merged, RecordChange.MERGED)


def _log_entry(command: RecordMethodCommand, record_id: UUID, now: datetime) -> CorrectionLogEntry:
    return CorrectionLogEntry(
        record_id=record_id,
        event_id=command.event_id,
        user_id=command.user_id,
        actor_id=command.actor_id,
        actor_kind=command.actor_kind,
        action=CorrectionAction.ADD,
        method=command.method,
        created_at=now,
        reason=command.reason,
        case_id=command.case_id,
    )
