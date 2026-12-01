"""Events consumed from media. Owner: media. Consumer: events.

`media.media.rejected` is declared by the media module. The two other events events subscribes to
(`_events.md`, purpose `event_photo`) are declared here as consumed-event placeholders, as
`reports_events.py` does for reports; nothing emits them yet. The media epic takes the
declarations over into its own module and removes this file.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

MEDIA_HIDDEN: Final = "media.media.hidden"
MEDIA_HIDDEN_VERSION: Final = 1
MEDIA_RESTORED: Final = "media.media.restored"
MEDIA_RESTORED_VERSION: Final = 1

MEDIA_PLACEHOLDER_EVENTS: Final = (
    EventDefinition(MEDIA_HIDDEN, MEDIA_HIDDEN_VERSION),
    EventDefinition(MEDIA_RESTORED, MEDIA_RESTORED_VERSION),
)
