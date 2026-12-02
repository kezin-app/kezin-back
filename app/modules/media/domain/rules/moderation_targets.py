"""Which reports events change an image (`_events.md`; BRQ-11 A12, R10; BRQ-13 A18).

`target_id` is the media id for `avatar`, `cover_photo` and `photo` targets (Decision Q-MEDIA-2).
"""

from typing import Final

MEDIA_TARGET_TYPES: Final = frozenset({"avatar", "cover_photo", "photo"})
# Actions that hide an image: a moderator's profile photo hide, a content removal and the system
# R13 hide (`hide_content` on a photo).
HIDE_ACTION_TYPES: Final = frozenset({"hide_profile_photo", "hide_content", "remove_content"})
RESTRICT_FILE_JOB_NAME: Final = "media.restrict_file"
RESTRICT: Final = "restrict"
RESTORE: Final = "restore"


def is_media_target(target_type: str) -> bool:
    return target_type in MEDIA_TARGET_TYPES


def is_hide_action(action_type: str) -> bool:
    return action_type in HIDE_ACTION_TYPES
