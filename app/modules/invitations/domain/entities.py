from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.modules.invitations.domain.enums import (
    CooldownSource,
    CooldownStatus,
    ExpiredReason,
    InvitationStatus,
    PrivateLinkStatus,
)


@dataclass(frozen=True, slots=True)
class PrivateLink:
    """One private link of a Private Event (invitations.md §2 `private_links`)."""

    id: UUID
    event_id: UUID
    status: PrivateLinkStatus
    expires_at: datetime | None
    max_uses: int | None
    uses_count: int
    created_by: UUID
    created_at: datetime
    ended_at: datetime | None
    expired_reason: ExpiredReason | None
    replaced_by_id: UUID | None


@dataclass(frozen=True, slots=True)
class PrivateLinkRedemption:
    private_link_id: UUID
    user_id: UUID
    event_id: UUID
    redeemed_at: datetime
    join_counted_at: datetime | None


@dataclass(frozen=True, slots=True)
class Invitation:
    id: UUID
    event_id: UUID
    sender_id: UUID
    recipient_id: UUID
    status: InvitationStatus
    delivered: bool
    sender_local_date: date
    created_at: datetime
    decided_at: datetime | None
    report_case_id: UUID | None


@dataclass(frozen=True, slots=True)
class InvitationCooldown:
    id: UUID
    user_id: UUID
    status: CooldownStatus
    source: CooldownSource
    decision_id: UUID
    applied_at: datetime
    until: datetime
    ended_at: datetime | None
    lift_reason: str | None
    case_id: UUID | None
