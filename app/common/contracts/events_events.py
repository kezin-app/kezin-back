"""Events consumed from the events module. Owner: events. Consumer: reports.

The events epic does not exist yet, so the five events reports subscribes to (`_events.md`) are
declared here as consumed-event placeholders, as `reports_events.py` was for users; nothing
emits them yet. The events epic takes the declarations over into its own module.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

EVENT_PUBLISHED: Final = "events.event.published"
EVENT_PUBLISHED_VERSION: Final = 2
EVENT_REVIEW_REQUESTED: Final = "events.event.review_requested"
EVENT_REVIEW_REQUESTED_VERSION: Final = 2
EVENT_HIDDEN: Final = "events.event.hidden"
EVENT_HIDDEN_VERSION: Final = 2
EVENT_UNPUBLISHED: Final = "events.event.unpublished"
EVENT_UNPUBLISHED_VERSION: Final = 2
EVENT_MODERATION_ACTION_REJECTED: Final = "events.moderation_action.rejected"
EVENT_MODERATION_ACTION_REJECTED_VERSION: Final = 1

EVENTS_EVENTS: Final = (
    EventDefinition(EVENT_PUBLISHED, EVENT_PUBLISHED_VERSION),
    EventDefinition(EVENT_REVIEW_REQUESTED, EVENT_REVIEW_REQUESTED_VERSION),
    EventDefinition(EVENT_HIDDEN, EVENT_HIDDEN_VERSION),
    EventDefinition(EVENT_UNPUBLISHED, EVENT_UNPUBLISHED_VERSION),
    EventDefinition(EVENT_MODERATION_ACTION_REJECTED, EVENT_MODERATION_ACTION_REJECTED_VERSION),
)
