"""Events chats emits that notifications consumes. Owner: chats. Consumer: notifications.

INTERIM: the chats epic does not exist yet, so the events notifications subscribes to
(`_events.md`) are declared here as consumed-event placeholders, as `participations_events.py`
does; nothing emits them yet. The owner epic takes the declaration over into its own module and
deletes this file.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

MESSAGE_SENT: Final = "chats.message.sent"
MESSAGE_SENT_VERSION: Final = 1
READ_MARKER_MOVED: Final = "chats.read_marker.moved"
READ_MARKER_MOVED_VERSION: Final = 1

CHATS_EVENTS: Final = (
    EventDefinition(MESSAGE_SENT, MESSAGE_SENT_VERSION),
    EventDefinition(READ_MARKER_MOVED, READ_MARKER_MOVED_VERSION),
)
