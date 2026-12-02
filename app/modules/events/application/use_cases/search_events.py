from dataclasses import replace
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.feed_preferences import FeedPreferencesReader
from app.common.contracts.media import MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.modules.events.application.dto import EventCardPageDto, FeedQueryDto
from app.modules.events.application.operations.build_event_selection_operation import (
    build_event_selection,
)
from app.modules.events.application.operations.load_event_cards_operation import (
    load_event_cards,
)
from app.modules.events.application.operations.load_organizer_blocks_operation import (
    load_organizer_blocks,
)
from app.modules.events.application.operations.select_event_ids_operation import (
    select_event_ids,
)
from app.modules.events.domain.exceptions import SearchQueryTooShortError
from app.modules.events.domain.interfaces.repositories import EventRepository

MIN_QUERY_LENGTH = 2


class SearchEventsUseCase:
    """`events_search_events` (events.yaml; BRQ-03 S4.2, S4.3, A4, R1-R3; BRQ-12 R2).

    Case-insensitive search of title and description over the same selection as the feed: Public
    published events of the city that are not over, minus organizers who blocked the viewer, with
    the same filters. Private events never match. Relevance puts title matches before description
    matches, then start time. Nothing matching is an empty page. The use case reads only.
    """

    def __init__(
        self,
        *,
        events: EventRepository,
        membership: EventMembershipReader,
        blocks: BlockReader,
        catalogs: CatalogReader,
        preferences: FeedPreferencesReader,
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
        self._catalogs = catalogs
        self._preferences = preferences
        self._places = places
        self._media = media
        self._persons = persons
        self._event_stats = event_stats
        self._attendance_stats = attendance_stats
        self._clock = clock

    async def execute(self, query: FeedQueryDto, viewer_id: UUID | None) -> EventCardPageDto:
        now = self._clock()
        text = (query.query or "").strip()
        if len(text) < MIN_QUERY_LENGTH:
            raise SearchQueryTooShortError()
        criteria = await build_event_selection(
            query=replace(query, query=text),
            viewer_id=viewer_id,
            now=now,
            ranked=False,
            search=True,
            catalogs=self._catalogs,
            blocks=self._blocks,
            preferences=self._preferences,
        )
        page = await select_event_ids(
            events=self._events,
            membership=self._membership,
            criteria=criteria,
            has_free_seats=query.has_free_seats,
            page_number=query.page_number,
            limit=query.limit,
        )
        loaded = await self._events.get_events(page.ids)
        selected = [loaded[event_id] for event_id in page.ids if event_id in loaded]
        organizers = await load_organizer_blocks(
            persons=self._persons,
            event_stats=self._event_stats,
            attendance_stats=self._attendance_stats,
            organizer_ids={event.organizer_id for event in selected},
        )
        cards = await load_event_cards(
            events=self._events,
            membership=self._membership,
            catalogs=self._catalogs,
            places=self._places,
            media=self._media,
            selected=selected,
            organizers=organizers,
            viewer_id=viewer_id,
            now=now,
        )
        return EventCardPageDto(
            items=tuple(cards),
            page_number=query.page_number,
            limit=query.limit,
            total_items=page.total_items,
            is_signed_in=viewer_id is not None,
        )
