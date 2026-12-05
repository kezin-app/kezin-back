from collections.abc import Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.common.contracts.media import MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.events.application.dto import EventCardPageDto, SavedListQueryDto
from app.modules.events.application.operations.load_event_cards_operation import (
    load_event_cards,
)
from app.modules.events.application.operations.load_organizer_blocks_operation import (
    load_organizer_blocks,
)
from app.modules.events.domain.entities import SavedEventRef
from app.modules.events.domain.enums import EventType, SavedSortKey
from app.modules.events.domain.interfaces.repositories import EventRepository
from app.modules.events.domain.rules.saved_visibility import is_saved_event_listed

SAVED_SORT_KEYS = [key.value for key in SavedSortKey]


class ListSavedEventsUseCase:
    """`events_list_saved_events` (events.yaml; Decision Q-SAVE; BRQ-03 S1.4, A5; BRQ-04 R12).

    The user's saved events that are still visible to them: never draft, under review or hidden,
    Private Events only while they organize or attend, never the events of an organizer who
    blocked them; cancelled events stay. Cards come from the feed's mapper. Visibility depends on
    ports, so the whole (small) saved list is filtered before the page is cut. Reads only.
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

    async def execute(self, query: SavedListQueryDto, user_id: UUID) -> EventCardPageDto:
        sort_key = _resolve_sort_key(query.sort_key)
        refs = await self._events.list_saved_event_refs(
            user_id, sort_key=sort_key, descending=query.descending
        )
        listed = await self._listed(refs, user_id)
        offset = (query.page_number - 1) * query.limit
        page_ids = [ref.event_id for ref in listed[offset : offset + query.limit]]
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
            viewer_id=user_id,
            now=self._clock(),
        )
        return EventCardPageDto(
            items=tuple(cards),
            page_number=query.page_number,
            limit=query.limit,
            total_items=len(listed),
            is_signed_in=True,
        )

    async def _listed(self, refs: Sequence[SavedEventRef], user_id: UUID) -> list[SavedEventRef]:
        if not refs:
            return []
        blockers = await self._blocks.get_blocker_ids(user_id)
        private_ids = [ref.event_id for ref in refs if ref.type is EventType.PRIVATE]
        relations = (
            await self._membership.get_user_relations(user_id, private_ids) if private_ids else {}
        )
        return [
            ref
            for ref in refs
            if is_saved_event_listed(
                event_type=ref.type,
                is_organizer=ref.organizer_id == user_id,
                is_going=(
                    ref.event_id in relations
                    and relations[ref.event_id].relation is ViewerRelation.GOING
                ),
                organizer_blocked_viewer=ref.organizer_id in blockers,
            )
        ]


def _resolve_sort_key(sort_key: str) -> SavedSortKey:
    try:
        return SavedSortKey(sort_key)
    except ValueError:
        raise InvalidSortKeyError(sort_key, SAVED_SORT_KEYS) from None
