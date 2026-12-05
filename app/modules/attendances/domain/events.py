"""Events attendances emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event."""

from collections.abc import Sequence
from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.attendances_events import (
    EVENT_EVALUATED,
    EVENT_EVALUATED_VERSION,
    RECORDING_CORRECTED,
    RECORDING_CORRECTED_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.domain.rules.method_spelling import public_method_name

RECORD_CREATED: Final = "attendances.record.created"
RECORD_CREATED_VERSION: Final = 1
RECORD_REMOVED: Final = "attendances.record.removed"
RECORD_REMOVED_VERSION: Final = 1

ATTENDANCES_EVENTS: Final = (
    EventDefinition(RECORD_CREATED, RECORD_CREATED_VERSION),
    EventDefinition(RECORD_REMOVED, RECORD_REMOVED_VERSION),
    EventDefinition(EVENT_EVALUATED, EVENT_EVALUATED_VERSION),
    EventDefinition(RECORDING_CORRECTED, RECORDING_CORRECTED_VERSION),
)


def record_created_event(
    *,
    record_id: UUID,
    event_id: UUID,
    user_id: UUID,
    methods: Sequence[AttendanceMethod],
    is_author: bool,
    created_at: datetime,
) -> DomainEvent:
    """`attendances.record.created` v1; the aggregate is the meetup (`event_id`)."""
    return DomainEvent(
        name=RECORD_CREATED,
        version=RECORD_CREATED_VERSION,
        aggregate_id=event_id,
        payload={
            "record_id": record_id,
            "event_id": event_id,
            "user_id": user_id,
            "methods": [public_method_name(method) for method in methods],
            "is_author": is_author,
            "created_at": created_at,
        },
    )


def event_evaluated_event(
    *,
    event_id: UUID,
    organizer_id: UUID,
    start_at: datetime,
    recording_status: RecordingStatus,
    participant_user_ids: Sequence[UUID],
    confirmations_count: int,
    evaluated_at: datetime,
) -> DomainEvent:
    """`attendances.event.evaluated` v1, emitted once per event by the evaluation."""
    return DomainEvent(
        name=EVENT_EVALUATED,
        version=EVENT_EVALUATED_VERSION,
        aggregate_id=event_id,
        payload={
            "event_id": event_id,
            "organizer_id": organizer_id,
            "start_at": start_at,
            "recording_status": recording_status.value,
            "participant_user_ids": list(participant_user_ids),
            "confirmations_count": confirmations_count,
            "evaluated_at": evaluated_at,
        },
    )


def record_removed_event(
    *,
    record_id: UUID,
    event_id: UUID,
    user_id: UUID,
    is_author: bool,
    actor_kind: str,
    removed_at: datetime,
) -> DomainEvent:
    """`attendances.record.removed` v1; `actor_kind` is `organizer` or `staff`
    (`domain/rules/removal_actor.py`)."""
    return DomainEvent(
        name=RECORD_REMOVED,
        version=RECORD_REMOVED_VERSION,
        aggregate_id=event_id,
        payload={
            "record_id": record_id,
            "event_id": event_id,
            "user_id": user_id,
            "is_author": is_author,
            "actor_kind": actor_kind,
            "removed_at": removed_at,
        },
    )


def recording_corrected_event(
    *,
    event_id: UUID,
    organizer_id: UUID,
    start_at: datetime,
    recording_status: RecordingStatus,
    participant_user_ids: Sequence[UUID],
    confirmations_count: int,
    corrected_at: datetime,
) -> DomainEvent:
    """`attendances.recording.corrected` v1, emitted by every staff correction after the window
    (BRQ-13 S7 step 4; BRQ-06 A8). Consumers handle it as they handle `event.evaluated`."""
    return DomainEvent(
        name=RECORDING_CORRECTED,
        version=RECORDING_CORRECTED_VERSION,
        aggregate_id=event_id,
        payload={
            "event_id": event_id,
            "organizer_id": organizer_id,
            "start_at": start_at,
            "recording_status": recording_status.value,
            "participant_user_ids": list(participant_user_ids),
            "confirmations_count": confirmations_count,
            "corrected_at": corrected_at,
        },
    )
