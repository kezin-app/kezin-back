"""Processing state and moderation visibility transitions (media.md §3).

Two independent machines: `status` (`uploading` to `ready` or `rejected`) and `visibility`
(`visible`, `hidden`, `removed`). A moderator's restore returns `hidden` to `visible`; `removed`
is final.
"""

from typing import Final

from app.modules.media.domain.enums import MediaStatus, MediaVisibility

_STATUS_TRANSITIONS: Final = {
    MediaStatus.UPLOADING: frozenset({MediaStatus.READY, MediaStatus.REJECTED}),
    MediaStatus.READY: frozenset[MediaStatus](),
    MediaStatus.REJECTED: frozenset[MediaStatus](),
}
_VISIBILITY_TRANSITIONS: Final = {
    MediaVisibility.VISIBLE: frozenset({MediaVisibility.HIDDEN}),
    MediaVisibility.HIDDEN: frozenset({MediaVisibility.VISIBLE, MediaVisibility.REMOVED}),
    MediaVisibility.REMOVED: frozenset[MediaVisibility](),
}


def can_change_status(current: MediaStatus, target: MediaStatus) -> bool:
    return target in _STATUS_TRANSITIONS[current]


def can_change_visibility(current: MediaVisibility, target: MediaVisibility) -> bool:
    return target in _VISIBILITY_TRANSITIONS[current]


def is_displayable(status: MediaStatus, visibility: MediaVisibility) -> bool:
    """Only a ready, visible image resolves to a display value (BRQ-02 A16; BRQ-11 AC11)."""
    return status is MediaStatus.READY and visibility is MediaVisibility.VISIBLE
