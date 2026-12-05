from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.participations.domain.entities import (
    Confirmation,
    EventCounter,
    Participation,
    Restriction,
    WaitingEntry,
)


@dataclass(frozen=True)
class EventTallies:
    """Counts of one event beyond the counter's `going_count`."""

    confirmed_count: int  # going participants with a confirmed confirmation
    pending_count: int
    waitlist_count: int


@dataclass(frozen=True)
class GoingParticipant:
    participation_id: UUID
    user_id: UUID
    joined_at: datetime
    confirmation: Confirmation | None


class ParticipationRepository(Protocol):
    async def get_counter(self, event_id: UUID) -> EventCounter | None: ...

    async def get_counters(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventCounter]: ...

    async def get_tallies(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventTallies]: ...

    async def get_latest_participation(
        self, event_id: UUID, user_id: UUID
    ) -> Participation | None: ...

    async def list_active_participations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, Participation]: ...  # going or pending, by event

    async def list_waiting_entries_of_user(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, WaitingEntry]: ...  # by event, with positions

    async def get_confirmations(
        self, participation_ids: Sequence[UUID]
    ) -> Mapping[UUID, Confirmation]: ...

    async def list_going(self, event_id: UUID) -> Sequence[GoingParticipant]: ...  # by joined_at

    async def list_waiting_user_ids(self, event_id: UUID) -> Sequence[UUID]: ...  # queue order

    async def list_pending_user_ids(self, event_id: UUID) -> Sequence[UUID]: ...

    async def count_user_active(self, user_id: UUID) -> tuple[int, int, int]: ...

    # going, waiting, pending

    async def list_active_restrictions(
        self, user_id: UUID, now: datetime
    ) -> Sequence[Restriction]: ...  # active and not past ends_at

    async def list_restricted_user_ids(
        self, user_ids: Sequence[UUID], now: datetime
    ) -> frozenset[UUID]: ...
