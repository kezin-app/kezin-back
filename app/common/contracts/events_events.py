"""Names and versions of the events events that other modules subscribe to (`_events.md`).

Events declares and emits them in `app/modules/events/domain/events.py`; a unit test compares
the two. The constants live here because consumers (invitations, reports, later chats, plans,
attendances, notifications) import them.
"""

from typing import Final

EVENT_PUBLISHED: Final = "events.event.published"
EVENT_PUBLISHED_VERSION: Final = 2
EVENT_CHANGED: Final = "events.event.changed"
EVENT_CHANGED_VERSION: Final = 2
EVENT_CANCELLED: Final = "events.event.cancelled"
EVENT_CANCELLED_VERSION: Final = 2
EVENT_REVIEW_REQUESTED: Final = "events.event.review_requested"
EVENT_REVIEW_REQUESTED_VERSION: Final = 2
EVENT_HIDDEN: Final = "events.event.hidden"
EVENT_HIDDEN_VERSION: Final = 2
EVENT_UNPUBLISHED: Final = "events.event.unpublished"
EVENT_UNPUBLISHED_VERSION: Final = 2
EVENT_REVIEW_DECLINED: Final = "events.event.review_declined"
EVENT_REVIEW_DECLINED_VERSION: Final = 1
EVENT_DELETED: Final = "events.event.deleted"
EVENT_DELETED_VERSION: Final = 1
EVENT_PLACE_HOURS_CONFLICT_DETECTED: Final = "events.event.place_hours_conflict_detected"
EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION: Final = 1
EVENT_PHOTO_REMOVED: Final = "events.event.photo_removed"
EVENT_PHOTO_REMOVED_VERSION: Final = 1
MODERATION_ACTION_REJECTED: Final = "events.moderation_action.rejected"
MODERATION_ACTION_REJECTED_VERSION: Final = 1
# Reserved: declared by events, never emitted in the MVP (Decision Q-EVENTS-8).
EVENT_DATA_PURGED: Final = "events.event.data_purged"
EVENT_DATA_PURGED_VERSION: Final = 1
