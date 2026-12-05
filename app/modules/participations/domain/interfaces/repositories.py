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
from app.modules.participations.domain.enums import EndReason, WaitlistStatus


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

    # Writes. Every seat change runs after `lock_counter` in the same transaction; lock order:
    # counter row, then participation rows.

    async def lock_counter(self, event_id: UUID) -> EventCounter | None: ...  # FOR UPDATE

    async def lock_latest_participation(
        self, event_id: UUID, user_id: UUID
    ) -> Participation | None: ...  # FOR UPDATE

    async def add_participation(self, participation: Participation) -> None: ...

    async def add_going(self, event_id: UUID) -> None: ...  # going_count + 1 (CHECK guards it)

    async def cancel_request(self, participation_id: UUID, now: datetime) -> Participation: ...

    async def remove_going(self, event_id: UUID) -> None: ...  # going_count - 1

    async def end_participation(
        self,
        participation_id: UUID,
        *,
        end_reason: EndReason,
        late_withdrawal: bool,
        now: datetime,
    ) -> Participation: ...  # going -> left

    async def complete_promoted_request(
        self, participation_id: UUID, now: datetime
    ) -> Participation: ...  # approved-while-full request: pending -> going on promotion

    async def add_waiting_entry(self, entry: WaitingEntry) -> None: ...

    async def get_waiting_head(self, event_id: UUID) -> WaitingEntry | None: ...  # position 1

    async def close_waiting_entry(
        self, entry_id: UUID, status: WaitlistStatus, now: datetime
    ) -> None: ...  # waiting -> promoted | left


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
