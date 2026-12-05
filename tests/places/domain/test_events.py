from datetime import UTC, datetime
from uuid import uuid4

from app.common.contracts import places_events
from app.modules.places.domain.events import (
    PLACES_EVENTS,
    place_archived_event,
    place_updated_event,
)


def test_places_declares_the_events_its_consumers_import() -> None:
    assert PLACES_EVENTS == places_events.PLACES_EVENTS


def test_the_payloads_follow_the_event_catalog() -> None:
    place_id, now = uuid4(), datetime(2026, 12, 1, tzinfo=UTC)

    updated = place_updated_event(place_id, ("opening_hours",), hours_changed=True, updated_at=now)
    archived = place_archived_event(place_id, archived_at=now)

    assert (updated.name, updated.version, updated.aggregate_type) == (
        "places.place.updated",
        1,
        "place",
    )
    assert updated.payload == {
        "place_id": place_id,
        "changed_fields": ["opening_hours"],
        "hours_changed": True,
        "updated_at": now,
    }
    assert archived.payload == {"place_id": place_id, "archived_at": now}
