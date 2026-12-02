from typing import Any

import pytest

from app.core.dependencies import build_subscribers


@pytest.mark.parametrize(
    ("name", "event_name", "event_version"),
    [
        ("media.hide_on_moderation", "reports.moderation_action.applied", 3),
        ("media.restore_on_revert", "reports.moderation_action.reverted", 2),
        ("media.remove_on_finalize", "reports.moderation_action.finalized", 1),
        ("media.release_case_media", "reports.case.purged", 1),
    ],
)
def test_each_subscriber_is_bound_to_its_event_and_version(
    name: str, event_name: str, event_version: int
) -> None:
    by_name: dict[str, Any] = {item.name: item for item in build_subscribers()}

    assert (by_name[name].event_name, by_name[name].event_version) == (
        event_name,
        event_version,
    )
