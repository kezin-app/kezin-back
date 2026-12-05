from datetime import timedelta
from uuid import UUID

from app.modules.notifications.domain.rules.merge import (
    MERGE_WINDOW,
    merge_event_change_params,
    merge_key,
)
from app.modules.notifications.domain.rules.params import NotificationParams


def test_the_merge_window_is_ten_minutes_and_the_key_names_the_event() -> None:
    event_id = UUID("00000000-0000-4000-8000-000000000001")

    assert MERGE_WINDOW == timedelta(minutes=10)
    assert merge_key(event_id) == "n4:00000000-0000-4000-8000-000000000001"


def test_old_keeps_the_first_values_and_new_takes_the_latest() -> None:
    first: NotificationParams = {
        "event_title": "Hike",
        "old": {"start_at": "t0"},
        "new": {"start_at": "t1"},
    }
    second: NotificationParams = {
        "event_title": "Hike to the lake",
        "old": {"start_at": "t1", "place_name": "Park"},
        "new": {"start_at": "t2", "place_name": "Lake"},
    }

    merged = merge_event_change_params(first, second)

    assert merged == {
        "event_title": "Hike to the lake",
        "old": {"start_at": "t0", "place_name": "Park"},
        "new": {"start_at": "t2", "place_name": "Lake"},
    }


def test_a_merge_without_old_values_keeps_the_existing_ones() -> None:
    merged = merge_event_change_params({"old": {"end_at": "e0"}, "new": {"end_at": "e1"}}, {})

    assert merged == {"old": {"end_at": "e0"}, "new": {"end_at": "e1"}}
