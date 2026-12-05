"""Events media emits that other modules consume. Owner: media. Consumer: events.

Media declares and emits `media.media.rejected`, `hidden` and `restored` (`_events.md`) and
registers them in its own module; the names and versions are here so a consumer subscribes
without importing the media module.
"""

from typing import Final

MEDIA_REJECTED: Final = "media.media.rejected"
MEDIA_REJECTED_VERSION: Final = 1
MEDIA_HIDDEN: Final = "media.media.hidden"
MEDIA_HIDDEN_VERSION: Final = 1
MEDIA_RESTORED: Final = "media.media.restored"
MEDIA_RESTORED_VERSION: Final = 1

EVENT_PHOTO_PURPOSE: Final = "event_photo"
