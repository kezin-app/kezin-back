"""Events attendances emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event."""

from typing import Final

from app.common.events.envelope import EventDefinition

RECORD_CREATED: Final = "attendances.record.created"
RECORD_CREATED_VERSION: Final = 1
RECORD_REMOVED: Final = "attendances.record.removed"
RECORD_REMOVED_VERSION: Final = 1
EVENT_EVALUATED: Final = "attendances.event.evaluated"
EVENT_EVALUATED_VERSION: Final = 1
RECORDING_CORRECTED: Final = "attendances.recording.corrected"
RECORDING_CORRECTED_VERSION: Final = 1

ATTENDANCES_EVENTS: Final = (
    EventDefinition(RECORD_CREATED, RECORD_CREATED_VERSION),
    EventDefinition(RECORD_REMOVED, RECORD_REMOVED_VERSION),
    EventDefinition(EVENT_EVALUATED, EVENT_EVALUATED_VERSION),
    EventDefinition(RECORDING_CORRECTED, RECORDING_CORRECTED_VERSION),
)
