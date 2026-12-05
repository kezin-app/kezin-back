"""Events consumed from places. Owner: places. Consumer: events.

The names and versions of the two events events subscribes to (`_events.md`). Places declares
and emits them in `app/modules/places/domain/events.py`; a unit test compares the two. The
constants and this tuple stay here because consumers import them.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

PLACE_UPDATED: Final = "places.place.updated"
PLACE_UPDATED_VERSION: Final = 1
PLACE_ARCHIVED: Final = "places.place.archived"
PLACE_ARCHIVED_VERSION: Final = 1

PLACES_EVENTS: Final = (
    EventDefinition(PLACE_UPDATED, PLACE_UPDATED_VERSION),
    EventDefinition(PLACE_ARCHIVED, PLACE_ARCHIVED_VERSION),
)
