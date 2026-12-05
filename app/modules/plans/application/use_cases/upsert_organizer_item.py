import logging
from dataclasses import dataclass
from uuid import UUID, uuid4

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrganizerItemSource:
    """The facts of an `events.event.published`, `review_requested` or `review_declined`
    delivery the organizer item needs: ids and the envelope order, never the payload times."""

    event_id: UUID
    organizer_id: UUID
    aggregate_seq: int


class UpsertOrganizerItemUseCase:
    """Keep the Organizer's item of an event under review, published or returned as a draft
    (BRQ-08 S1 step 1, A3; `plans.md` §6.2; AD-16 T1-T4). The item is `organizing`; the event
    state (Under review, Published, returned draft) is read live through `EventReader` when the
    list is read, so all three events write the same row. A resume only refreshes it.

    Writes: the event's item lock (D-PLN-36), then the organizer item (locked). Skips an erased Organizer (AD-4 tombstone), an
    event `EventReader` no longer knows, and an event not newer than the item's last applied
    `aggregate_seq`. Times come from `EventReader.get_event`, read after the lock, never from the
    payload copy; an existing `cancelled_at` is kept, an empty one takes `EventReader`'s.
    """

    def __init__(
        self,
        items: PlanItemRepository,
        accounts: AccountReader,
        events: EventReader,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._items = items
        self._accounts = accounts
        self._events = events
        self._clock = clock

    async def execute(self, source: OrganizerItemSource) -> bool:
        if await self._accounts.filter_erased([source.organizer_id]):
            logger.info("plans_organizer_item_skipped reason=erased event_id=%s", source.event_id)
            return False
        await self._items.lock_event_items(source.event_id)
        facts = await self._events.get_event(source.event_id)
        if facts is None:
            logger.info("plans_organizer_item_skipped reason=no_event event_id=%s", source.event_id)
            return False
        existing = await self._items.get(
            source.organizer_id, source.event_id, PlanItemRole.ORGANIZER, for_update=True
        )
        if existing is not None and existing.source_aggregate_seq >= source.aggregate_seq:
            return False
        await self._items.upsert(
            PlanItem(
                id=existing.id if existing is not None else uuid4(),
                user_id=source.organizer_id,
                event_id=source.event_id,
                role=PlanItemRole.ORGANIZER,
                relation=PlanItemRelation.ORGANIZING,
                participation_id=None,
                start_at=facts.start_at,
                end_at=facts.end_at,
                cancelled_at=(existing.cancelled_at if existing is not None else None)
                or facts.cancelled_at,
                source_aggregate_seq=source.aggregate_seq,
                updated_at=self._clock(),
            )
        )
        return True
