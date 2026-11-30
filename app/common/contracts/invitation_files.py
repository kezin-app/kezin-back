"""Invitation admin reader. Owner: invitations. Consumer: reports (invitation-report file view,
BRQ-13 S9, A24, A25).

Until the invitations epic, reports binds it to an `INTERIM (epic 10)` adapter.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class InvitationFacts:
    invitation_id: UUID
    event_id: UUID
    sender_id: UUID
    recipient_id: UUID
    created_at: datetime


@dataclass(frozen=True)
class SenderInvitationHistory:
    sent_total: int
    sent_last_30_days: int
    reported_last_30_days: int
    cooldown_until: datetime | None


class InvitationAdminReader(Protocol):
    async def get_invitation(self, invitation_id: UUID) -> InvitationFacts | None: ...

    async def get_sender_history(self, sender_id: UUID) -> SenderInvitationHistory: ...
