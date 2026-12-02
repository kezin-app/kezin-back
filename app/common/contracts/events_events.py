"""Events consumed from events. Owner: events. Consumer: reports.

The names and versions of the five events reports subscribes to (`_events.md`). Events declares
and emits them in `app/modules/events/domain/events.py`; the constants live here because a
module never imports another module.
"""

from typing import Final

EVENT_PUBLISHED: Final = "events.event.published"
EVENT_PUBLISHED_VERSION: Final = 2
EVENT_REVIEW_REQUESTED: Final = "events.event.review_requested"
EVENT_REVIEW_REQUESTED_VERSION: Final = 2
EVENT_HIDDEN: Final = "events.event.hidden"
EVENT_HIDDEN_VERSION: Final = 2
EVENT_UNPUBLISHED: Final = "events.event.unpublished"
EVENT_UNPUBLISHED_VERSION: Final = 2
MODERATION_ACTION_REJECTED: Final = "events.moderation_action.rejected"
MODERATION_ACTION_REJECTED_VERSION: Final = 1
