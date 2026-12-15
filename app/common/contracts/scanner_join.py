"""Scanner join port. Owner: participations. Consumer: attendances.

A person at the door joins and is confirmed in one step (BRQ-05 A13, AC16; BRQ-06 A2). Until the
attendances epic binds it, attendances keeps its own `INTERIM (epic 17)` adapter, if any.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class ScannerJoinRefusal(StrEnum):
    EVENT_STARTED = "event_started"
    APPROVAL_ONLY = "approval_only"
    # Also: organizer block on a Public Event, frozen event (Decision D-A2).
    RESTRICTION_NOT_MET = "restriction_not_met"
    # A Private Event without a join right, or one whose organizer blocked the user (D-A2).
    JOIN_RIGHT_REQUIRED = "join_right_required"
    GENDER_NOT_DECLARED = "gender_not_declared"
    EVENT_FULL = "event_full"
    PHONE_VERIFICATION_REQUIRED = "phone_verification_required"
    RISK_ACKNOWLEDGMENT_REQUIRED = "risk_acknowledgment_required"


@dataclass(frozen=True)
class ScannerJoinCheck:
    eligible: bool
    refusal: ScannerJoinRefusal | None


class ScannerJoinRefused(Exception):
    """The scan result attendances maps from `refusal`."""

    def __init__(self, refusal: ScannerJoinRefusal) -> None:
        super().__init__(refusal.value)
        self.refusal = refusal


class ScannerJoinService(Protocol):
    """Writing port (AD-3): runs on the caller's `AsyncSession` and never commits.

    Raises `ScannerJoinRefused`. Lock order: `attendance_event_states` row (caller), then the
    `participation_event_counters` row, then the `participations` insert. Emits
    `participations.participation.joined` (join_path scanner) and
    `participations.confirmation.confirmed` (source scanner) in the caller's transaction.
    """

    async def check(self, event_id: UUID, user_id: UUID) -> ScannerJoinCheck:
        """Read-only."""
        ...

    async def join_and_confirm(self, session: AsyncSession, event_id: UUID, user_id: UUID) -> UUID:
        """Re-checks under the counter lock; returns the participation id."""
        ...
