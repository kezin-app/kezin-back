import pytest

from app.modules.media.domain.enums import MediaStatus, MediaVisibility
from app.modules.media.domain.rules import state_transitions


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        (MediaStatus.UPLOADING, MediaStatus.READY, True),
        (MediaStatus.UPLOADING, MediaStatus.REJECTED, True),
        (MediaStatus.READY, MediaStatus.REJECTED, False),
        (MediaStatus.REJECTED, MediaStatus.READY, False),
        (MediaStatus.READY, MediaStatus.UPLOADING, False),
    ],
)
def test_status_transitions(current: MediaStatus, target: MediaStatus, allowed: bool) -> None:
    assert state_transitions.can_change_status(current, target) is allowed


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        (MediaVisibility.VISIBLE, MediaVisibility.HIDDEN, True),
        (MediaVisibility.HIDDEN, MediaVisibility.VISIBLE, True),
        (MediaVisibility.HIDDEN, MediaVisibility.REMOVED, True),
        (MediaVisibility.VISIBLE, MediaVisibility.REMOVED, False),
        (MediaVisibility.REMOVED, MediaVisibility.VISIBLE, False),
    ],
)
def test_visibility_transitions(
    current: MediaVisibility, target: MediaVisibility, allowed: bool
) -> None:
    assert state_transitions.can_change_visibility(current, target) is allowed


def test_only_ready_visible_images_are_displayable() -> None:
    assert state_transitions.is_displayable(MediaStatus.READY, MediaVisibility.VISIBLE)
    assert not state_transitions.is_displayable(MediaStatus.READY, MediaVisibility.HIDDEN)
    assert not state_transitions.is_displayable(MediaStatus.UPLOADING, MediaVisibility.VISIBLE)
    assert not state_transitions.is_displayable(MediaStatus.REJECTED, MediaVisibility.VISIBLE)
