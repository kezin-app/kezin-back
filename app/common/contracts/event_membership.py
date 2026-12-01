"""Event membership port. Owner: participations. Consumers: events, chats, notifications,
attendances, plans, invitations, users (deletion preview), analytics.

Until the participations epic, events binds it to an `INTERIM (epic 14)` adapter with no
participations.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID


class ViewerRelation(StrEnum):
    NONE = "none"
    PENDING = "pending"
    WAITLISTED = "waitlisted"
    GOING = "going"


class ConfirmationState(StrEnum):
    NONE = "none"
    CONFIRMED = "confirmed"
    RESET = "reset"


@dataclass(frozen=True)
class EventParticipationCounts:
    event_id: UUID
    going_count: int  # joined participants, the Organizer excluded (Decision Q-PARTICIPATIONS-1)
    seats_left: int  # capacity - 1 - going_count, never below 0 (capacity counts the Organizer)
    confirmed_count: int
    unconfirmed_count: int
    pending_count: int
    waitlist_count: int


@dataclass(frozen=True)
class ParticipantFact:
    participation_id: UUID
    user_id: UUID
    joined_at: datetime
    confirmation: ConfirmationState


@dataclass(frozen=True)
class UserEventRelation:
    event_id: UUID
    relation: ViewerRelation
    participation_id: UUID | None
    waitlist_position: int | None
    confirmation: ConfirmationState | None


class JoinAvailability(StrEnum):
    JOIN = "join"
    REQUEST = "request"
    JOIN_WAITLIST = "join_waitlist"
    RESTRICTION_NOT_MET = "restriction_not_met"
    MEMBER = "member"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class UserActiveParticipationCounts:
    going_count: int
    waitlist_count: int
    pending_count: int


class EventMembershipReader(Protocol):
    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool: ...

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation: ...

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]: ...

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]: ...

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]: ...

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]: ...

    async def count_joined(self, event_id: UUID) -> int: ...

    async def count_confirmations(self, event_id: UUID) -> int: ...

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]: ...

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts: ...

    async def get_going_counts_at_start(self, event_ids: Sequence[UUID]) -> Mapping[UUID, int]: ...

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]: ...
