from typing import Any

import pytest

from app.core.dependencies import build_subscribers


@pytest.mark.parametrize(
    ("name", "event_name", "event_version"),
    [
        ("users.apply_moderation_hold", "reports.moderation_action.applied", 3),
        ("users.release_reverted_hold", "reports.moderation_action.reverted", 2),
        ("users.release_ended_hold", "reports.moderation_action.ended", 2),
        ("users.delete_on_age_check_expired", "reports.age_check.expired", 1),
        ("users.delete_on_age_check_confirmed", "reports.age_check.confirmed", 1),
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
