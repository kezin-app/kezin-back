from uuid import uuid4

from app.modules.notifications.domain.rules.event_reactions import (
    change_values,
    is_private_event,
    snapshot_audience,
)

OLD = {
    "start_at": "2026-12-10T14:00:00+00:00",
    "end_at": "2026-12-10T16:00:00+00:00",
    "location_text": "Abay 1",
    "meeting_point_text": "By the fountain",
}
NEW = {
    "start_at": "2026-12-10T15:00:00+00:00",
    "end_at": "2026-12-10T17:00:00+00:00",
    "location_text": "Abay 5",
    "meeting_point_text": None,
}


def test_the_audience_is_the_snapshot_without_repeats_in_payload_order() -> None:
    first, second, third = uuid4(), uuid4(), uuid4()

    assert snapshot_audience([first, second], [second, third]) == [first, second, third]
    assert snapshot_audience([], []) == []


def test_only_the_changed_schedule_and_place_fields_become_old_and_new() -> None:
    old, new = change_values(["title", "start_at", "location"], OLD, NEW)

    assert old == {"start_at": OLD["start_at"], "place_name": "Abay 1"}
    assert new == {"start_at": NEW["start_at"], "place_name": "Abay 5"}


def test_a_meeting_point_that_was_removed_is_the_empty_text() -> None:
    old, new = change_values(["meeting_point"], OLD, NEW)

    assert old == {"meeting_point": "By the fountain"}
    assert new == {"meeting_point": ""}


def test_an_edit_of_other_fields_has_no_values() -> None:
    assert change_values(["title", "capacity", "photos"], OLD, NEW) == ({}, {})


def test_only_the_private_type_is_private() -> None:
    assert is_private_event("private") is True
    assert is_private_event("public") is False
    assert is_private_event(None) is False
