"""Names and versions of the events events that other modules subscribe to (`_events.md`).

Events declares and emits them in `app/modules/events/domain/events.py`; a unit test compares
the two. The constants live here because consumers (invitations, later chats, plans,
attendances, notifications) import them.
"""

from typing import Final

EVENT_PUBLISHED: Final = "events.event.published"
EVENT_PUBLISHED_VERSION: Final = 2
EVENT_CHANGED: Final = "events.event.changed"
EVENT_CHANGED_VERSION: Final = 2
EVENT_CANCELLED: Final = "events.event.cancelled"
EVENT_CANCELLED_VERSION: Final = 2
