"""INTERIM (epic 14): stands in for participations `EventMembershipReader` until the
participations epic.

No participation exists yet: every relation is `none`, every count is zero and every event has
`capacity - 1` seats. It replaces the users `INTERIM (epic 3)` adapter and answers the methods
events calls too. Capacity, state, start and policy come from events' own repository, never from
another module's tables.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.clock import utc_now
from app.common.contracts.event_membership import (
    ConfirmationState,
    EventParticipationCounts,
    JoinAvailability,
    ParticipantFact,
    UserActiveParticipationCounts,
    UserEventRelation,
    ViewerRelation,
)
from app.modules.events.domain.enums import EventState, JoinPolicy
from app.modules.events.domain.interfaces.repositories import EventRepository

_NO_PARTICIPATIONS = UserActiveParticipationCounts(going_count=0, waitlist_count=0, pending_count=0)


class NoParticipationsMembershipReader:
    """INTERIM (epic 14): stands in for participations `EventMembershipReader` until the
    participations epic."""

    def __init__(self, events: EventRepository) -> None:
        self._events = events

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return False

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        return ViewerRelation.NONE

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        return {
            event_id: UserEventRelation(
                event_id=event_id,
                relation=ViewerRelation.NONE,
                participation_id=None,
                waitlist_position=None,
                confirmation=ConfirmationState.NONE,
            )
            for event_id in event_ids
        }

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return ()

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return ()

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]:
        return ()

    async def count_joined(self, event_id: UUID) -> int:
        return 0

    async def count_confirmations(self, event_id: UUID) -> int:
        return 0

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        facts = await self._events.get_membership_facts(event_ids)
        return {
            event_id: EventParticipationCounts(
                event_id=event_id,
                going_count=0,
                seats_left=max(fact.capacity - 1, 0),
                confirmed_count=0,
                unconfirmed_count=0,
                pending_count=0,
                waitlist_count=0,
            )
            for event_id, fact in facts.items()
        }

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        return _NO_PARTICIPATIONS

    async def get_going_counts_at_start(self, event_ids: Sequence[UUID]) -> Mapping[UUID, int]:
        return {event_id: 0 for event_id in event_ids}

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]:
        facts = await self._events.get_membership_facts(event_ids)
        now = utc_now()
        availability: dict[UUID, JoinAvailability] = {}
        for event_id, fact in facts.items():
            if fact.organizer_id == viewer_id:
                availability[event_id] = JoinAvailability.MEMBER
            elif fact.state is not EventState.PUBLISHED or fact.start_at <= now:
                availability[event_id] = JoinAvailability.UNAVAILABLE
            elif fact.join_policy is JoinPolicy.OPEN:
                availability[event_id] = JoinAvailability.JOIN
            else:
                availability[event_id] = JoinAvailability.REQUEST
        return availability
