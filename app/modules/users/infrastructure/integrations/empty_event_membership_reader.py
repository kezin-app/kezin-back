"""INTERIM (epic 3): stands in for participations `EventMembershipReader` until the
participations epic.

No participation exists yet: zero joins, requests and waitlist entries. The methods users does
not call raise `NotImplementedError`.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.event_membership import (
    EventParticipationCounts,
    JoinAvailability,
    ParticipantFact,
    UserActiveParticipationCounts,
    UserEventRelation,
    ViewerRelation,
)

_NOT_IN_INTERIM = "EventMembershipReader.{method} arrives with the participations epic"
_NO_PARTICIPATIONS = UserActiveParticipationCounts(going_count=0, waitlist_count=0, pending_count=0)


class EmptyEventMembershipReader:
    """INTERIM (epic 3): stands in for participations `EventMembershipReader` until the
    participations epic."""

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="is_joined"))

    async def get_viewer_relation(self, event_id: UUID, user_id: UUID) -> ViewerRelation:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_viewer_relation"))

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_user_relations"))

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="list_joined_user_ids"))

    async def list_waitlisted_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="list_waitlisted_user_ids"))

    async def list_participants(self, event_id: UUID) -> Sequence[ParticipantFact]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="list_participants"))

    async def count_joined(self, event_id: UUID) -> int:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="count_joined"))

    async def count_confirmations(self, event_id: UUID) -> int:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="count_confirmations"))

    async def get_counts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventParticipationCounts]:
        return {}

    async def count_user_active(self, user_id: UUID) -> UserActiveParticipationCounts:
        return _NO_PARTICIPATIONS

    async def get_going_counts_at_start(self, event_ids: Sequence[UUID]) -> Mapping[UUID, int]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_going_counts_at_start"))

    async def get_join_availability(
        self, event_ids: Sequence[UUID], viewer_id: UUID
    ) -> Mapping[UUID, JoinAvailability]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_join_availability"))
