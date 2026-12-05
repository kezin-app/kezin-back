from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from app.modules.participations.domain.enums import (
    AdminParticipationKind,
    ConfirmationSource,
    ConfirmationStatus,
    Decision,
    EndReason,
    ExpiryReason,
    JoinPath,
    ParticipationStatus,
    RestrictionSource,
)


@dataclass(frozen=True, slots=True)
class EventCounter:
    """The seat lock row with the event terms copied by `ParticipationTermsService`."""

    event_id: UUID
    organizer_id: UUID
    capacity: int  # includes the Organizer (Q-PARTICIPATIONS-1)
    going_count: int  # the Organizer excluded
    start_at: datetime
    end_at: datetime
    last_material_change_at: datetime | None
    joinable: bool
    going_count_at_start: int | None
    start_processed_at: datetime | None
    cancelled_at: datetime | None

    @property
    def participant_seats(self) -> int:
        return self.capacity - 1

    @property
    def seats_left(self) -> int:
        return max(self.participant_seats - self.going_count, 0)

    @property
    def is_full(self) -> bool:
        return self.going_count >= self.participant_seats


@dataclass(frozen=True, slots=True)
class Participation:
    id: UUID
    event_id: UUID
    user_id: UUID
    status: ParticipationStatus
    join_path: JoinPath
    via_reliability_restriction: bool
    requested_at: datetime | None
    decision: Decision | None
    decided_by: UUID | None
    decided_at: datetime | None
    expiry_reason: ExpiryReason | None
    joined_at: datetime | None
    left_at: datetime | None
    end_reason: EndReason | None
    late_withdrawal: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class WaitingEntry:
    """A waiting Waitlist entry with its derived position (1 = next in line)."""

    id: UUID
    event_id: UUID
    user_id: UUID
    participation_id: UUID | None
    is_priority: bool
    created_at: datetime
    position: int


@dataclass(frozen=True, slots=True)
class Confirmation:
    participation_id: UUID
    status: ConfirmationStatus
    source: ConfirmationSource
    confirmed_at: datetime
    reset_at: datetime | None


@dataclass(frozen=True, slots=True)
class Restriction:
    """A row of the approval-only restriction projection (AD-17)."""

    id: UUID
    user_id: UUID
    source: RestrictionSource
    decision_id: UUID
    reason_code: str
    metric_percent: int | None
    applied_at: datetime
    ends_at: datetime | None
    active: bool


@dataclass(frozen=True, slots=True)
class ReliabilitySample:
    """One confirmed participation of a user in an evaluated event (BRQ-02 S3 step 1)."""

    event_id: UUID
    event_start_at: datetime
    attended: bool


ADMIN_PARTICIPATION_SORT_KEYS: Final = ("created_at", "event_start_at")


@dataclass(frozen=True, slots=True)
class AdminParticipationRow:
    """One row of the staff "events joined" list (BRQ-13 S3 step 2): a participation or a
    Waitlist entry of one user. Waitlist rows carry no join path, flags or confirmation."""

    id: UUID
    kind: AdminParticipationKind
    event_id: UUID
    status: str  # ParticipationStatus for a participation, WaitlistStatus for an entry
    join_path: JoinPath | None
    confirmed: bool | None
    late_withdrawal: bool
    via_reliability_restriction: bool
    end_reason: EndReason | None
    created_at: datetime
    joined_at: datetime | None
    left_at: datetime | None
