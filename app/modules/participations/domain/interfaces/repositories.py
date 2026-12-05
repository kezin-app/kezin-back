from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.participations.domain.entities import (
    AdminParticipationRow,
    Confirmation,
    EventCounter,
    Participation,
    ReliabilitySample,
    Restriction,
    WaitingEntry,
)
from app.modules.participations.domain.enums import (
    AdminParticipationKind,
    ConfirmationSource,
    Decision,
    EndReason,
    ExpiryReason,
    JoinPath,
    LiftReason,
    OverrideAction,
    RestrictionSource,
    WaitlistStatus,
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

    # Organizer lists (BRQ-05 S2 step 2, S3, R11). Undecided pending requests by request time;
    # waiting entries in promotion order with their positions.

    async def list_open_requests(
        self, event_id: UUID, *, ascending: bool, offset: int, limit: int
    ) -> Sequence[Participation]: ...

    async def count_open_requests(self, event_id: UUID) -> int: ...

    async def list_waitlist(
        self, event_id: UUID, *, ascending: bool, offset: int, limit: int
    ) -> Sequence[WaitingEntry]: ...

    async def count_waitlist(self, event_id: UUID) -> int: ...

    async def get_waiting_entry(
        self, event_id: UUID, entry_id: UUID
    ) -> WaitingEntry | None: ...  # waiting only, with its position

    async def list_counters_of_user_relations(
        self, user_id: UUID, now: datetime, *, organizer_id: UUID | None = None
    ) -> Sequence[EventCounter]: ...

    # Counters, by event id, of the events not cancelled and not ended at `now` where the user
    # has a going or pending participation or a waiting entry; `organizer_id` keeps that
    # organizer's events only.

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

    async def lock_participation(
        self, participation_id: UUID
    ) -> Participation | None: ...  # FOR UPDATE

    async def add_participation(self, participation: Participation) -> None: ...

    async def decide_request(
        self,
        participation_id: UUID,
        *,
        decision: Decision,
        decided_by: UUID,
        now: datetime,
        seat: bool,
    ) -> Participation: ...  # approved with a seat -> going; declined -> declined; else pending

    async def add_override_log(
        self,
        *,
        organizer_id: UUID,
        user_id: UUID,
        event_id: UUID,
        participation_id: UUID,
        action: OverrideAction,
        now: datetime,
    ) -> None: ...  # immutable (BRQ-05 R5)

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
        self, participation_id: UUID, now: datetime, join_path: JoinPath
    ) -> Participation: ...  # approved-while-full request: pending -> going on promotion

    async def confirm_attendance(
        self, participation: Participation, *, source: ConfirmationSource, now: datetime
    ) -> Confirmation: ...  # none or reset -> confirmed (BRQ-05 R7, A8)

    async def add_waiting_entry(self, entry: WaitingEntry) -> None: ...

    async def get_waiting_head(self, event_id: UUID) -> WaitingEntry | None: ...  # position 1

    async def close_waiting_entry(
        self, entry_id: UUID, status: WaitlistStatus, now: datetime
    ) -> None: ...  # waiting -> promoted | left

    # Event terms (`ParticipationTermsService`, the start job and the events reactions). The
    # counter columns below are written only here (AD-3, AD-16); none touches `going_count`.

    async def add_counter(self, counter: EventCounter) -> None: ...

    async def update_counter_terms(
        self,
        event_id: UUID,
        *,
        capacity: int,
        start_at: datetime,
        end_at: datetime,
        material_change_at: datetime | None,
    ) -> None: ...  # a None material change keeps the stored one

    async def set_counter_joinable(self, event_id: UUID, joinable: bool) -> None: ...

    async def mark_counter_cancelled(self, event_id: UUID, now: datetime) -> None: ...

    async def mark_start_processed(
        self, event_id: UUID, *, going_count_at_start: int, now: datetime
    ) -> None: ...

    async def list_start_due(self, now: datetime, limit: int) -> Sequence[UUID]: ...

    # started, not processed, not cancelled

    async def expire_pending_requests(
        self, event_id: UUID, reason: ExpiryReason, now: datetime
    ) -> Sequence[Participation]: ...  # pending -> expired, approved-while-full ones included

    async def close_waiting_entries(
        self, event_id: UUID, reason: ExpiryReason, now: datetime
    ) -> Sequence[WaitingEntry]: ...  # waiting -> closed, in queue order

    async def reset_confirmations(
        self, event_id: UUID, now: datetime
    ) -> Sequence[UUID]: ...  # confirmed -> reset for going participants; their user ids


class ReliabilityRepository(Protocol):
    """Reliability samples and the restriction projection (BRQ-02 S3, R4; AD-17)."""

    async def list_sample_population(self, event_id: UUID, start_at: datetime) -> Sequence[UUID]:
        """User ids going at start with a confirmed confirmation (Q-PARTICIPATIONS-6): still
        going, or ended at or after the start."""
        ...

    async def upsert_samples(
        self,
        event_id: UUID,
        event_start_at: datetime,
        attended_by_user: Mapping[UUID, bool],
        *,
        counted: bool,
        now: datetime,
    ) -> None: ...

    async def lock_user(self, user_id: UUID) -> None: ...

    # transaction-scoped advisory lock: one recalculation of a user at a time

    async def list_latest_counted_samples(
        self, user_id: UUID, limit: int
    ) -> Sequence[ReliabilitySample]: ...  # newest event start first

    async def list_active_restrictions(
        self, user_id: UUID, now: datetime
    ) -> Sequence[Restriction]: ...  # active and not past ends_at

    async def get_restriction(self, restriction_id: UUID) -> Restriction | None: ...

    async def create_restriction_if_absent(
        self,
        *,
        user_id: UUID,
        source: RestrictionSource,
        decision_id: UUID,
        reason_code: str,
        metric_percent: int | None,
        applied_at: datetime,
        ends_at: datetime | None,
        case_id: UUID | None,
    ) -> Restriction | None: ...  # None when a row of the decision exists (idempotent)

    async def lift_restriction(
        self, decision_id: UUID, *, lift_reason: LiftReason, lifted_at: datetime
    ) -> Restriction | None: ...  # None when no active row of the decision exists


class AdminParticipationRepository(Protocol):
    """Read side of `admin_participations_list_participations` (staff only)."""

    async def list_user_page(
        self,
        user_id: UUID,
        kind: AdminParticipationKind | None,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[AdminParticipationRow], int]: ...  # rows, total


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
