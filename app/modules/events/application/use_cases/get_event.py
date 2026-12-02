from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from app.common.clock import Clock, utc_now
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.localization.service import get_locale
from app.modules.events.application.dto import (
    EventLocationDto,
    EventPageDto,
    PlaceCardDto,
    PlaceHoursDto,
)
from app.modules.events.application.mappers.event_page_mapper import (
    to_participation_counts,
    to_review_info,
    to_viewer_state,
    to_visible_photos,
)
from app.modules.events.application.operations.load_organizer_blocks_operation import (
    load_organizer_blocks,
)
from app.modules.events.application.operations.resolve_event_audience_operation import (
    resolve_event_audience,
)
from app.modules.events.domain.entities import Event
from app.modules.events.domain.enums import EventAudience, EventState
from app.modules.events.domain.interfaces.repositories import EventRepository
from app.modules.events.domain.rules.author_actions import (
    available_author_actions,
    cancellation_would_count,
)

ALMATY = ZoneInfo("Asia/Almaty")


class GetEventUseCase:
    """`events_get_event` (events.yaml; BRQ-12 S1, A1-A6, A10, R1, R3, R5; BRQ-05 S6, R11, R12;
    BRQ-04 S7.6, S8, R15; BRQ-03 R9; BRQ-14 A7; BRQ-11 R6).

    One page per audience: organizer, member, public, guest or restricted. Whatever hides an event
    from the viewer answers EVENT_NOT_FOUND. The Join button is read from
    `EventMembershipReader.get_join_availability` and never computed here (adversary F10). The
    place, category and city are named in the request language. The use case reads only.
    """

    def __init__(
        self,
        *,
        events: EventRepository,
        membership: EventMembershipReader,
        blocks: BlockReader,
        join_rights: EventJoinRightReader,
        catalogs: CatalogReader,
        places: PlaceCatalogReader,
        media: MediaReader,
        persons: PersonReader,
        event_stats: OrganizerEventStatsReader,
        attendance_stats: AttendanceStatsReader,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._membership = membership
        self._blocks = blocks
        self._join_rights = join_rights
        self._catalogs = catalogs
        self._places = places
        self._media = media
        self._persons = persons
        self._event_stats = event_stats
        self._attendance_stats = attendance_stats
        self._clock = clock

    async def execute(self, event_id: UUID, viewer_id: UUID | None) -> EventPageDto:
        now = self._clock()
        language = get_locale()
        resolved = await resolve_event_audience(
            events=self._events,
            membership=self._membership,
            blocks=self._blocks,
            join_rights=self._join_rights,
            event_id=event_id,
            viewer_id=viewer_id,
        )
        event, audience = resolved.event, resolved.audience
        counts = (await self._membership.get_counts([event.id])).get(event.id)
        joined_count = counts.going_count if counts else 0
        seats_left = counts.seats_left if counts else max(event.capacity - 1, 0)
        category = await self._catalog_item(
            await self._catalogs.get_categories([event.category_id], language), event.category_id
        )
        organizers = await load_organizer_blocks(
            persons=self._persons,
            event_stats=self._event_stats,
            attendance_stats=self._attendance_stats,
            organizer_ids=[event.organizer_id],
        )
        viewer = None
        if audience is not EventAudience.ORGANIZER and viewer_id is not None:
            availability = (await self._membership.get_join_availability([event.id], viewer_id))[
                event.id
            ]
            viewer = to_viewer_state(
                relation=resolved.relation,
                is_saved=await self._events.is_saved(viewer_id, event.id),
                join_availability=availability,
            )
        is_organizer = audience is EventAudience.ORGANIZER
        confirmed_count = counts.confirmed_count if counts else 0
        return EventPageDto(
            audience=audience,
            event=event,
            category=category,
            location=await self._location(event, language),
            photos=await self._photos(event),
            organizer=organizers[event.organizer_id],
            joined_count=joined_count,
            seats_left=seats_left,
            viewer=viewer,
            participation_counts=to_participation_counts(counts) if is_organizer else None,
            available_actions=(
                available_author_actions(
                    event_type=event.type,
                    state=event.state,
                    first_published_at=event.first_published_at,
                    start_at=event.start_at,
                    end_at=event.end_at,
                    now=now,
                )
                if is_organizer
                else ()
            ),
            review=to_review_info(event) if is_organizer else None,
            cancellation_counts_in_reputation=self._cancellation_counts(
                event, joined_count, confirmed_count, now
            )
            if is_organizer
            else False,
        )

    @staticmethod
    def _cancellation_counts(
        event: Event, joined_count: int, confirmed_count: int, now: datetime
    ) -> bool:
        if event.state is EventState.CANCELLED:
            return bool(event.cancellation and event.cancellation.counted)
        return cancellation_would_count(
            state=event.state,
            joined_count=joined_count,
            confirmed_count=confirmed_count,
            start_at=event.start_at,
            now=now,
        )

    @staticmethod
    async def _catalog_item(
        items: Mapping[UUID, CatalogItemValue], item_id: UUID
    ) -> CatalogItemValue:
        item = items.get(item_id)
        if item is None:
            raise InvalidDependencyStateError("catalogs")
        return item

    async def _location(self, event: Event, language: str) -> EventLocationDto:
        cities = await self._catalogs.get_cities([event.city_id], language)
        district = None
        if event.district_id is not None:
            districts = await self._catalogs.get_districts([event.district_id], language)
            district = await self._catalog_item(districts, event.district_id)
        return EventLocationDto(
            address=event.location_address,
            point=event.location_point,
            city=await self._catalog_item(cities, event.city_id),
            district=district,
            place=await self._place_card(event, language),
        )

    async def _place_card(self, event: Event, language: str) -> PlaceCardDto | None:
        place_id = event.location_place_id
        if place_id is None:
            return None
        place = (await self._places.get_places([place_id], language)).get(place_id)
        if place is None or place.is_archived:
            return None
        hours = await self._places.get_day_hours(
            place_id, event.start_at.astimezone(ALMATY).date(), language
        )
        availability = await self._places.check_availability(place_id, event.start_at, event.end_at)
        cover = None
        if place.cover_media_id is not None:
            image = (await self._media.get_images([place.cover_media_id])).get(place.cover_media_id)
            cover = (
                replace(image, alt_text=image.alt_text or place.cover_alt_text)
                if image is not None
                else None
            )
        return PlaceCardDto(
            place_id=place.place_id,
            name=place.name,
            kind=place.kind,
            kind_label=place.kind_label,
            cover=cover,
            hours=PlaceHoursDto(
                on_date=hours.date,
                is_closed=hours.is_closed,
                intervals=hours.intervals,
                access_note=hours.access_note,
                availability=availability,
                checked_at=hours.checked_at,
            ),
        )

    async def _photos(self, event: Event) -> tuple[MediaImageValue, ...]:
        photos = await self._events.list_photos(event.id)
        if not photos:
            return ()
        images = await self._media.get_images([photo.media_id for photo in photos])
        return to_visible_photos(photos, images)
