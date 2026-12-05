import logging
from dataclasses import dataclass
from uuid import UUID, uuid4

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository
from app.modules.plans.domain.rules.participant_items import describes_current, is_replayed

logger = logging.getLogger(__name__)

_CURRENT_RELATION = {
    ViewerRelation.NONE: None,
    ViewerRelation.PENDING: PlanItemRelation.PENDING,
    ViewerRelation.WAITLISTED: PlanItemRelation.WAITLISTED,
    ViewerRelation.GOING: PlanItemRelation.GOING,
}


@dataclass(frozen=True)
class ParticipantItemSource:
    """The facts of one `participations.*` delivery the participant item needs: ids and the
    envelope order, never the payload times.

    `relation` is the relation the event leaves the user in (None: the event ends it).
    `participation_id` is the participation (= join request) the relation belongs to, None for
    a plain waitlist entry. `aggregate_type`, `aggregate_id` and `aggregate_seq` are the
    envelope's: the seq is compared with the item's only within one aggregate (D-PLN-20).
    """

    user_id: UUID
    event_id: UUID
    relation: PlanItemRelation | None
    participation_id: UUID | None
    aggregate_type: str
    aggregate_id: UUID
    aggregate_seq: int


class ProjectParticipantItemUseCase:
    """Keep a user's participant item in step with their join request, participation and
    waitlist entry (BRQ-08 S1 step 1, A4, A10, AC1, AC6, AC13; `plans.md` §2, §6.2).

    Writes: the participant item, under the event's item lock taken first (it exists even
    before the row does, and orders the write after the time and cancellation writes of story
    18-3: D-PLN-24). Skips an erased user (AD-4 tombstone) and an
    event of the item's own participation that is not newer than its last applied
    `aggregate_seq`. Otherwise the live relation from `EventMembershipReader` decides (events
    of different aggregates have no common order, D-PLN-20): a relation is written only while
    it is the current one, and an ending event deletes the item only when the stored relation is
    no longer current. Times and `cancelled_at` of a new item come from `EventReader`, never
    from the payload; an item whose event `EventReader` no longer knows is not created.
    """

    def __init__(
        self,
        items: PlanItemRepository,
        accounts: AccountReader,
        events: EventReader,
        memberships: EventMembershipReader,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._items = items
        self._accounts = accounts
        self._events = events
        self._memberships = memberships
        self._clock = clock

    async def execute(self, source: ParticipantItemSource) -> bool:
        if await self._accounts.filter_erased([source.user_id]):
            logger.info("plans_participant_item_skipped reason=erased event_id=%s", source.event_id)
            return False
        await self._items.lock_event_items(source.event_id)
        existing = await self._items.get(
            source.user_id, source.event_id, PlanItemRole.PARTICIPANT, for_update=True
        )
        if is_replayed(existing, source.aggregate_type, source.aggregate_id, source.aggregate_seq):
            return False
        current = (await self._memberships.get_user_relations(source.user_id, [source.event_id]))[
            source.event_id
        ]
        current_relation = _CURRENT_RELATION[current.relation]
        if source.relation is None:
            return await self._delete(existing, current_relation, current.participation_id)
        if not describes_current(
            source.relation, source.participation_id, current_relation, current.participation_id
        ):
            return False
        facts = await self._events.get_event(source.event_id)
        if facts is None:
            logger.info(
                "plans_participant_item_skipped reason=no_event event_id=%s", source.event_id
            )
            return False
        await self._items.upsert(
            PlanItem(
                id=existing.id if existing is not None else uuid4(),
                user_id=source.user_id,
                event_id=source.event_id,
                role=PlanItemRole.PARTICIPANT,
                relation=source.relation,
                participation_id=source.participation_id,
                start_at=facts.start_at,
                end_at=facts.end_at,
                cancelled_at=existing.cancelled_at
                if existing is not None and existing.cancelled_at is not None
                else facts.cancelled_at,
                source_aggregate_seq=source.aggregate_seq,
                updated_at=self._clock(),
            )
        )
        return True

    async def _delete(
        self,
        existing: PlanItem | None,
        current_relation: PlanItemRelation | None,
        current_participation_id: UUID | None,
    ) -> bool:
        if existing is None or describes_current(
            existing.relation,
            existing.participation_id,
            current_relation,
            current_participation_id,
        ):
            return False
        return await self._items.delete(existing.user_id, existing.event_id, existing.role)
