"""Scanner join port. Owner: participations. Consumer: attendances.

A person who scans the event QR without a participation may join and be checked in, before the
event starts (BRQ-05 A13, AC16; BRQ-06 A2). `check` is read-only; `join_and_confirm` re-checks
under the counter lock and writes in the caller's session without committing (AD-3).

Lock order: `attendance_event_states` row (caller), then the `participation_event_counters` row,
then the `participations` insert. Emits `participations.participation.joined` (join path
scanner) and `participations.confirmation.confirmed` (source scanner) in the caller's transaction.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class ScannerJoinRefusal(StrEnum):
    # RESTRICTION_NOT_MET also covers a Private Event without a join right, an Organizer block and
    # a frozen event (Decision D-A2).
    EVENT_STARTED = "event_started"
    APPROVAL_ONLY = "approval_only"
    RESTRICTION_NOT_MET = "restriction_not_met"
    GENDER_NOT_DECLARED = "gender_not_declared"
    EVENT_FULL = "event_full"
    PHONE_VERIFICATION_REQUIRED = "phone_verification_required"
    RISK_ACKNOWLEDGMENT_REQUIRED = "risk_acknowledgment_required"


@dataclass(frozen=True)
class ScannerJoinCheck:
    eligible: bool
    refusal: ScannerJoinRefusal | None


class ScannerJoinRefused(Exception):
    """Raised by `join_and_confirm`; attendances maps the refusal to the scan result."""

    def __init__(self, refusal: ScannerJoinRefusal) -> None:
        super().__init__(refusal.value)
        self.refusal = refusal


class ScannerJoinService(Protocol):
    async def check(self, event_id: UUID, user_id: UUID) -> ScannerJoinCheck: ...

    async def join_and_confirm(
        self, session: AsyncSession, event_id: UUID, user_id: UUID
    ) -> UUID: ...  # returns participation_id
