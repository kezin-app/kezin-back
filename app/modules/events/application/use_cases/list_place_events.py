from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.modules.events.application.dto import EventCardPageDto, PlaceEventsQueryDto
from app.modules.events.application.operations.load_event_cards_operation import (
    load_event_cards,
)
from app.modules.events.application.operations.load_organizer_blocks_operation import (
    load_organizer_blocks,
)
from app.modules.events.domain.interfaces.repositories import EventRepository


class ListPlaceEventsUseCase:
    """`events_list_place_events` (events.yaml; BRQ-04 S7.3, R24, AC31, AC32; BRQ-03 R1-R3).

    The published Public Events at one catalog place that have not started, nearest start first,
    minus the organizers who blocked the viewer. Cards come from the feed's mapper. A place the
    catalog does not know has no events, so it answers an empty page. Reads only.
    """

    def __init__(
        self,
        *,
        events: EventRepository,
        membership: EventMembershipReader,
        blocks: BlockReader,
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
        self._catalogs = catalogs
        self._places = places
        self._media = media
        self._persons = persons
        self._event_stats = event_stats
        self._attendance_stats = attendance_stats
        self._clock = clock

    async def execute(self, query: PlaceEventsQueryDto, viewer_id: UUID) -> EventCardPageDto:
        now = self._clock()
        page_ids, total_items = await self._events.select_upcoming_public_ids_at_place(
            query.place_id,
            now,
            await self._blocks.get_blocker_ids(viewer_id),
            offset=(query.page_number - 1) * query.limit,
            limit=query.limit,
        )
        loaded = await self._events.get_events(page_ids)
        selected = [loaded[event_id] for event_id in page_ids if event_id in loaded]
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
            total_items=total_items,
            is_signed_in=True,
        )
