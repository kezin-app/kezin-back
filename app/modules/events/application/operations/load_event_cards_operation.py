from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.localization.service import get_locale
from app.modules.events.application.dto import CardViewerStateDto, EventCardDto, OrganizerBlockDto
from app.modules.events.application.mappers.event_card_mapper import (
    to_card_viewer_state,
    to_event_card,
)
from app.modules.events.application.mappers.event_page_mapper import to_visible_photos
from app.modules.events.domain.entities import Event
from app.modules.events.domain.interfaces.repositories import EventRepository


async def load_event_cards(
    *,
    events: EventRepository,
    membership: EventMembershipReader,
    catalogs: CatalogReader,
    places: PlaceCatalogReader,
    media: MediaReader,
    selected: Sequence[Event],
    organizers: Mapping[UUID, OrganizerBlockDto],
    viewer_id: UUID | None,
    now: datetime,
) -> list[EventCardDto]:
    """The cards of the selected events, in the given order, for a guest or a signed-in viewer.

    Shared by the feed, search and saved lists, which load the events and their organizer blocks
    first. Names come in the request language. A signed-in card carries the viewer's own
    participation and saved state.
    """
    ordered = list(selected)
    if not ordered:
        return []
    ids = [event.id for event in ordered]
    language = get_locale()
    categories = await catalogs.get_categories(
        list({event.category_id for event in ordered}), language
    )
    cities = await catalogs.get_cities(list({event.city_id for event in ordered}), language)
    districts = await catalogs.get_districts(
        list({event.district_id for event in ordered if event.district_id is not None}), language
    )
    place_ids = [event.location_place_id for event in ordered if event.location_place_id]
    place_summaries = await places.get_places(place_ids, language) if place_ids else {}
    covers = await _covers(events, media, ids)
    counts = await membership.get_counts(ids)
    viewers = await _viewer_states(events, membership, viewer_id, ids)
    return [
        to_event_card(
            event=event,
            now=now,
            cover=covers.get(event.id),
            category=_required(categories, event.category_id),
            city=_required(cities, event.city_id),
            district=_required(districts, event.district_id) if event.district_id else None,
            place=place_summaries.get(event.location_place_id) if event.location_place_id else None,
            counts=counts.get(event.id),
            organizer=organizers[event.organizer_id],
            viewer=viewers.get(event.id),
        )
        for event in ordered
    ]


def _required(items: Mapping[UUID, CatalogItemValue], item_id: UUID) -> CatalogItemValue:
    item = items.get(item_id)
    if item is None:
        raise InvalidDependencyStateError("catalogs")
    return item


async def _covers(
    events: EventRepository, media: MediaReader, event_ids: Sequence[UUID]
) -> Mapping[UUID, MediaImageValue]:
    """The first photo that media still shows, for each event that has one."""
    photos = await events.list_photos_for_events(event_ids)
    media_ids = {photo.media_id for event_photos in photos.values() for photo in event_photos}
    images = await media.get_images(media_ids) if media_ids else {}
    covers: dict[UUID, MediaImageValue] = {}
    for event_id, event_photos in photos.items():
        visible = to_visible_photos(event_photos, images)
        if visible:
            covers[event_id] = visible[0]
    return covers


async def _viewer_states(
    events: EventRepository,
    membership: EventMembershipReader,
    viewer_id: UUID | None,
    event_ids: Sequence[UUID],
) -> Mapping[UUID, CardViewerStateDto]:
    if viewer_id is None:
        return {}
    relations = await membership.get_user_relations(viewer_id, event_ids)
    saved = await events.get_saved_event_ids(viewer_id, event_ids)
    return {
        event_id: to_card_viewer_state(relation=relations.get(event_id), is_saved=event_id in saved)
        for event_id in event_ids
    }
