"""Events places emits through the platform outbox (`_events.md`); registered in app/core.

The names and versions are the ones events consumes: `app/common/contracts/places_events.py`
keeps the constants and a unit test compares them.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.places_events import (
    PLACE_ARCHIVED,
    PLACE_ARCHIVED_VERSION,
    PLACE_UPDATED,
    PLACE_UPDATED_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition

PLACES_EVENTS: Final = (
    EventDefinition(PLACE_UPDATED, PLACE_UPDATED_VERSION),
    EventDefinition(PLACE_ARCHIVED, PLACE_ARCHIVED_VERSION),
)


def place_updated_event(
    place_id: UUID, changed_fields: tuple[str, ...], *, hours_changed: bool, updated_at: datetime
) -> DomainEvent:
    """`places.place.updated` v1: an admin edit or restore (places.md §6.1). Consumed by events,
    which re-checks upcoming events at the place when `hours_changed` (BRQ-04 A20)."""
    return DomainEvent(
        name=PLACE_UPDATED,
        aggregate_id=place_id,
        payload={
            "place_id": place_id,
            "changed_fields": list(changed_fields),
            "hours_changed": hours_changed,
            "updated_at": updated_at,
        },
        version=PLACE_UPDATED_VERSION,
    )


def place_archived_event(place_id: UUID, *, archived_at: datetime) -> DomainEvent:
    """`places.place.archived` v1: a place left the picker; events keep their address."""
    return DomainEvent(
        name=PLACE_ARCHIVED,
        aggregate_id=place_id,
        payload={"place_id": place_id, "archived_at": archived_at},
        version=PLACE_ARCHIVED_VERSION,
    )
