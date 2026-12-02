from datetime import datetime

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.event_membership import EventParticipationCounts, UserEventRelation
from app.common.contracts.media import MediaImageValue
from app.common.contracts.place_catalog import PlaceSummary
from app.modules.events.application.dto import CardViewerStateDto, EventCardDto, OrganizerBlockDto
from app.modules.events.application.mappers.event_page_mapper import to_participation
from app.modules.events.domain.entities import Event
from app.modules.events.domain.rules.time_groups import time_group

LOCATION_LABEL_MAX_LENGTH = 120


def to_location_label(event: Event, place: PlaceSummary | None) -> str:
    """The place name, or the start of the address when the event has no listed place."""
    if place is not None and not place.is_archived:
        return place.name[:LOCATION_LABEL_MAX_LENGTH]
    return event.location_address[:LOCATION_LABEL_MAX_LENGTH]


def to_card_viewer_state(
    *, relation: UserEventRelation | None, is_saved: bool
) -> CardViewerStateDto:
    status, waitlist_position = to_participation(relation)
    return CardViewerStateDto(
        is_saved=is_saved, participation_status=status, waitlist_position=waitlist_position
    )


def to_event_card(
    *,
    event: Event,
    now: datetime,
    cover: MediaImageValue | None,
    category: CatalogItemValue,
    city: CatalogItemValue,
    district: CatalogItemValue | None,
    place: PlaceSummary | None,
    counts: EventParticipationCounts | None,
    organizer: OrganizerBlockDto,
    viewer: CardViewerStateDto | None,
) -> EventCardDto:
    return EventCardDto(
        event=event,
        time_group=time_group(event.start_at, now),
        cover=cover,
        category=category,
        city=city,
        district=district,
        location_label=to_location_label(event, place),
        joined_count=counts.going_count if counts else 0,
        seats_left=counts.seats_left if counts else max(event.capacity - 1, 0),
        organizer=organizer,
        viewer=viewer,
    )
