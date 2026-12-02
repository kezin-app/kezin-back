"""Events consumed from places. Owner: places. Consumer: events.

The two events events subscribes to (`_events.md`) are declared here as consumed-event
placeholders, as `reports_events.py` does for reports; nothing emits them yet. The places epic
takes the declarations over into its own module.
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
