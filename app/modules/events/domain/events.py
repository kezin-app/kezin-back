"""Events the events module emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`.

The builders arrive with the stories that emit each event. `events.event.data_purged` is
reserved: it is declared so consumers may be written against it, and nothing emits it in the MVP
(Decision Q-EVENTS-8, DECISIONS.md).
"""

from typing import Final

from app.common.events.envelope import EventDefinition

EVENT_PUBLISHED: Final = "events.event.published"
EVENT_PUBLISHED_VERSION: Final = 2
EVENT_REVIEW_REQUESTED: Final = "events.event.review_requested"
EVENT_REVIEW_REQUESTED_VERSION: Final = 2
EVENT_REVIEW_DECLINED: Final = "events.event.review_declined"
EVENT_REVIEW_DECLINED_VERSION: Final = 1
EVENT_CHANGED: Final = "events.event.changed"
EVENT_CHANGED_VERSION: Final = 2
EVENT_HIDDEN: Final = "events.event.hidden"
EVENT_HIDDEN_VERSION: Final = 2
EVENT_UNPUBLISHED: Final = "events.event.unpublished"
EVENT_UNPUBLISHED_VERSION: Final = 2
EVENT_CANCELLED: Final = "events.event.cancelled"
EVENT_CANCELLED_VERSION: Final = 2
EVENT_STARTED: Final = "events.event.started"
EVENT_STARTED_VERSION: Final = 1
EVENT_COMPLETED: Final = "events.event.completed"
EVENT_COMPLETED_VERSION: Final = 1
EVENT_DELETED: Final = "events.event.deleted"
EVENT_DELETED_VERSION: Final = 1
EVENT_PLACE_HOURS_CONFLICT_DETECTED: Final = "events.event.place_hours_conflict_detected"
EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION: Final = 1
EVENT_PHOTO_REMOVED: Final = "events.event.photo_removed"
EVENT_PHOTO_REMOVED_VERSION: Final = 1
EVENT_DATA_PURGED: Final = "events.event.data_purged"  # reserved, never emitted
EVENT_DATA_PURGED_VERSION: Final = 1
MODERATION_ACTION_REJECTED: Final = "events.moderation_action.rejected"
MODERATION_ACTION_REJECTED_VERSION: Final = 1

# Declared but never emitted; a test asserts that no emit path names them.
RESERVED_EVENTS: Final = frozenset({EVENT_DATA_PURGED})

EVENTS_EVENTS: Final = (
    EventDefinition(EVENT_PUBLISHED, EVENT_PUBLISHED_VERSION),
    EventDefinition(EVENT_REVIEW_REQUESTED, EVENT_REVIEW_REQUESTED_VERSION),
    EventDefinition(EVENT_REVIEW_DECLINED, EVENT_REVIEW_DECLINED_VERSION),
    EventDefinition(EVENT_CHANGED, EVENT_CHANGED_VERSION),
    EventDefinition(EVENT_HIDDEN, EVENT_HIDDEN_VERSION),
    EventDefinition(EVENT_UNPUBLISHED, EVENT_UNPUBLISHED_VERSION),
    EventDefinition(EVENT_CANCELLED, EVENT_CANCELLED_VERSION),
    EventDefinition(EVENT_STARTED, EVENT_STARTED_VERSION),
    EventDefinition(EVENT_COMPLETED, EVENT_COMPLETED_VERSION),
    EventDefinition(EVENT_DELETED, EVENT_DELETED_VERSION),
    EventDefinition(
        EVENT_PLACE_HOURS_CONFLICT_DETECTED, EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION
    ),
    EventDefinition(EVENT_PHOTO_REMOVED, EVENT_PHOTO_REMOVED_VERSION),
    EventDefinition(EVENT_DATA_PURGED, EVENT_DATA_PURGED_VERSION),
    EventDefinition(MODERATION_ACTION_REJECTED, MODERATION_ACTION_REJECTED_VERSION),
)
