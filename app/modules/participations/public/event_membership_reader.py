from collections.abc import Callable, Mapping, Sequence
from datetime import date
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibility, ParticipantEligibilityReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.event_membership import (
    ConfirmationState,
    EventParticipationCounts,
    JoinAvailability,
    ParticipantFact,
    UserActiveParticipationCounts,
    UserEventRelation,
    ViewerRelation,
)
from app.modules.participations.domain.entities import Confirmation, EventCounter
from app.modules.participations.domain.enums import ConfirmationStatus, ParticipationStatus
from app.modules.participations.domain.interfaces.repositories import (
    EventTallies,
    ParticipationRepository,
)
from app.modules.participations.domain.rules.join_rules import (
    PRIVATE,
    JoinFacts,
    JoinMode,
    JoinRefusal,
    evaluate_join,
)

_NO_TALLIES = EventTallies(confirmed_count=0, pending_count=0, waitlist_count=0)
_AVAILABILITY_OF_REFUSAL = {
    JoinRefusal.ORGANIZER: JoinAvailability.MEMBER,
    JoinRefusal.RESTRICTION_NOT_MET: JoinAvailability.RESTRICTION_NOT_MET,
    JoinRefusal.GENDER_NOT_DECLARED: JoinAvailability.RESTRICTION_NOT_MET,
}


def _confirmation_state(confirmation: Confirmation | None) -> ConfirmationState:
    if confirmation is None:
        return ConfirmationState.NONE
    if confirmation.status is ConfirmationStatus.CONFIRMED:
        return ConfirmationState.CONFIRMED
    return ConfirmationState.RESET


def _counts(
    event_id: UUID, capacity: int, going_count: int, tallies: EventTallies
) -> EventParticipationCounts:
    return EventParticipationCounts(
        event_id=event_id,
        going_count=going_count,
        seats_left=max(capacity - 1 - going_count, 0),
        confirmed_count=tallies.confirmed_count,
        unconfirmed_count=max(going_count - tallies.confirmed_count, 0),
        pending_count=tallies.pending_count,
        waitlist_count=tallies.waitlist_count,
    )


class ParticipationsEventMembershipReader:
    """`EventMembershipReader` over participations' own tables (`participations.md` §5.1).

    `get_join_availability` evaluates exactly the rules the join enforces, through the one
    evaluator in `domain/rules/join_rules.py` (adversary F10). The other ports are built lazily:
    `EventReader` itself reads this reader for address visibility.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        events_for: Callable[[], EventReader],
        eligibility_for: Callable[[], ParticipantEligibilityReader],
        blocks_for: Callable[[], BlockReader],
        join_rights_for: Callable[[], EventJoinRightReader],
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._events_for = events_for
        self._eligibility_for = eligibility_for
        self._blocks_for = blocks_for
        self._join_rights_for = join_rights_for
        self._clock = clock

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return await self.get_viewer_relation(event_id, user_id) is ViewerRelation.GOING

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        relation = (await self.get_user_relations(user_id, [event_id]))[event_id]
        return relation.relation

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        ids = list(dict.fromkeys(event_ids))
        active = await self._participations.list_active_participations(user_id, ids)
        waiting = await self._participations.list_waiting_entries_of_user(user_id, ids)
        going_ids = [
            participation.id
            for participation in active.values()
            if participation.status is ParticipationStatus.GOING
        ]
        confirmations = await self._participations.get_confirmations(going_ids)
        relations: dict[UUID, UserEventRelation] = {}
        for event_id in ids:
            participation = active.get(event_id)
            entry = waiting.get(event_id)
            if entry is not None:
                relations[event_id] = UserEventRelation(
                    event_id=event_id,
                    relation=ViewerRelation.WAITLISTED,
                    participation_id=entry.participation_id,
                    waitlist_position=entry.position,
                    confirmation=None,
                )
            elif participation is not None and participation.status is ParticipationStatus.GOING:
                relations[event_id] = UserEventRelation(
                    event_id=event_id,
                    relation=ViewerRelation.GOING,
                    participation_id=participation.id,
                    waitlist_position=None,
                    confirmation=_confirmation_state(confirmations.get(participation.id)),
                )
            elif participation is not None:
                relations[event_id] = UserEventRelation(
                    event_id=event_id,
                    relation=ViewerRelation.PENDING,
                    participation_id=participation.id,
                    waitlist_position=None,
                    confirmation=None,
                )
            else:
                relations[event_id] = UserEventRelation(
                    event_id=event_id,
                    relation=ViewerRelation.NONE,
                    participation_id=None,
                    waitlist_position=None,
                    confirmation=None,
                )
        return relations

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return [going.user_id for going in await self._participations.list_going(event_id)]

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return await self._participations.list_waiting_user_ids(event_id)

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]:
        return [
            ParticipantFact(
                participation_id=going.participation_id,
                user_id=going.user_id,
                joined_at=going.joined_at,
                confirmation=_confirmation_state(going.confirmation),
            )
            for going in await self._participations.list_going(event_id)
        ]

    async def count_joined(self, event_id: UUID) -> int:
        counter = await self._participations.get_counter(event_id)
        return 0 if counter is None else counter.going_count

    async def count_confirmations(self, event_id: UUID) -> int:
        tallies = await self._participations.get_tallies([event_id])
        return tallies.get(event_id, _NO_TALLIES).confirmed_count

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        ids = list(dict.fromkeys(event_ids))
        counters = await self._participations.get_counters(ids)
        tallies = await self._participations.get_tallies(ids)
        counts = {
            event_id: _counts(
                event_id, counter.capacity, counter.going_count, tallies.get(event_id, _NO_TALLIES)
            )
            for event_id, counter in counters.items()
        }
        missing = [event_id for event_id in ids if event_id not in counters]
        if missing:
            # Never published: nobody joined yet; the capacity comes from events.
            for event_id, event in (await self._events_for().get_events(missing)).items():
                counts[event_id] = _counts(event_id, event.capacity, 0, _NO_TALLIES)
        return counts

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        going, waiting, pending = await self._participations.count_user_active(user_id)
        return UserActiveParticipationCounts(
            going_count=going, waitlist_count=waiting, pending_count=pending
        )

    async def get_going_counts_at_start(self, event_ids: Sequence[UUID]) -> Mapping[UUID, int]:
        counters = await self._participations.get_counters(list(dict.fromkeys(event_ids)))
        return {
            event_id: counter.going_count_at_start
            for event_id, counter in counters.items()
            if counter.going_count_at_start is not None
        }

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]:
        ids = list(dict.fromkeys(event_ids))
        events = await self._events_for().get_events(ids)
        if not events:
            return {}
        now = self._clock()
        counters = await self._participations.get_counters(list(events))
        relations = await self.get_user_relations(viewer_id, list(events))
        restricted = viewer_id in await self._participations.list_restricted_user_ids(
            [viewer_id], now
        )
        organizers = {event.organizer_id for event in events.values()}
        blocked_by = await self._blocks_for().has_blocked_batch(
            [(organizer_id, viewer_id) for organizer_id in organizers]
        )
        eligibility_on: dict[date, ParticipantEligibility] = {}
        availability: dict[UUID, JoinAvailability] = {}
        for event_id, event in events.items():
            if event.organizer_id == viewer_id or (
                relations[event_id].relation is not ViewerRelation.NONE
            ):
                availability[event_id] = JoinAvailability.MEMBER
                continue
            counter: EventCounter | None = counters.get(event_id)
            start_day = (counter.start_at if counter else event.start_at).date()
            if start_day not in eligibility_on:
                eligibility_on[start_day] = await self._eligibility_for().get_eligibility(
                    viewer_id, start_day
                )
            has_right = True
            if event.type == PRIVATE:
                has_right = (
                    await self._join_rights_for().get_join_right(event_id, viewer_id)
                ).granted
            verdict = evaluate_join(
                JoinFacts(
                    event=event,
                    counter=counter,
                    viewer_id=viewer_id,
                    now=now,
                    eligibility=eligibility_on[start_day],
                    restricted=restricted,
                    blocked_by_organizer=(event.organizer_id, viewer_id) in blocked_by,
                    has_join_right=has_right,
                ),
                check_preconditions=False,
            )
            if verdict.refusal is not None:
                availability[event_id] = _AVAILABILITY_OF_REFUSAL.get(
                    verdict.refusal, JoinAvailability.UNAVAILABLE
                )
            elif verdict.mode is JoinMode.REQUEST:
                availability[event_id] = JoinAvailability.REQUEST
            elif verdict.full:
                availability[event_id] = JoinAvailability.JOIN_WAITLIST
            else:
                availability[event_id] = JoinAvailability.JOIN
        return availability
