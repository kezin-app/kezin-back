from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.feed_preferences import FeedPreferencesReader
from app.modules.events.application.dto import FeedQueryDto
from app.modules.events.application.operations.build_event_selection_operation import (
    build_event_selection,
)
from app.modules.events.application.operations.select_event_ids_operation import (
    select_event_ids,
)
from app.modules.events.domain.interfaces.repositories import EventRepository


class CountFeedUseCase:
    """`events_count_feed` (events.yaml; BRQ-03 S3.2, R3, R5; BRQ-11 R6).

    The size of the selection the feed would page over for the same filters, blocks included.
    `district_id` is always a filter here. The use case reads only.
    """

    def __init__(
        self,
        *,
        events: EventRepository,
        membership: EventMembershipReader,
        blocks: BlockReader,
        catalogs: CatalogReader,
        preferences: FeedPreferencesReader,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._membership = membership
        self._blocks = blocks
        self._catalogs = catalogs
        self._preferences = preferences
        self._clock = clock

    async def execute(self, query: FeedQueryDto, viewer_id: UUID | None) -> int:
        criteria = await build_event_selection(
            query=query,
            viewer_id=viewer_id,
            now=self._clock(),
            ranked=False,
            catalogs=self._catalogs,
            blocks=self._blocks,
            preferences=self._preferences,
        )
        page = await select_event_ids(
            events=self._events,
            membership=self._membership,
            criteria=criteria,
            has_free_seats=query.has_free_seats,
            page_number=1,
            limit=1,
        )
        return page.total_items
