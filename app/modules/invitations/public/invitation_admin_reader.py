from datetime import timedelta
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.invitation_files import InvitationFacts, SenderInvitationHistory
from app.modules.invitations.domain.interfaces.repositories import (
    InvitationCooldownRepository,
    InvitationRepository,
)

WINDOW = timedelta(days=30)


class InvitationsInvitationAdminReader:
    """`InvitationAdminReader` for the reports file view (BRQ-13 S9, A24, A25): the invitation
    facts and the sender's history. `reported_last_30_days` is computed here from the invitations
    in status `reported` (invitations.md contract note); `cooldown_until` is the latest active
    projection row."""

    def __init__(
        self,
        invitations: InvitationRepository,
        cooldowns: InvitationCooldownRepository,
        clock: Clock = utc_now,
    ) -> None:
        self._invitations = invitations
        self._cooldowns = cooldowns
        self._clock = clock

    async def get_invitation(self, invitation_id: UUID) -> InvitationFacts | None:
        invitation = await self._invitations.get(invitation_id)
        if invitation is None:
            return None
        return InvitationFacts(
            invitation_id=invitation.id,
            event_id=invitation.event_id,
            sender_id=invitation.sender_id,
            recipient_id=invitation.recipient_id,
            created_at=invitation.created_at,
        )

    async def get_sender_history(self, sender_id: UUID) -> SenderInvitationHistory:
        now = self._clock()
        since = now - WINDOW
        cooldown = await self._cooldowns.get_latest_active(sender_id, now)
        return SenderInvitationHistory(
            sent_total=await self._invitations.count_sent(sender_id, since=None),
            sent_last_30_days=await self._invitations.count_sent(sender_id, since=since),
            reported_last_30_days=await self._invitations.count_reported(sender_id, since=since),
            cooldown_until=None if cooldown is None else cooldown.until,
        )
