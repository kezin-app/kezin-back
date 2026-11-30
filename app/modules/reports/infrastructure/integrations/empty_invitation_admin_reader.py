"""INTERIM (epic 10): stands in for invitations `InvitationAdminReader` until epic 16.

No invitation exists yet: none is found and every sender history is empty, with no cooldown.
"""

from uuid import UUID

from app.common.contracts.invitation_files import InvitationFacts, SenderInvitationHistory


class EmptyInvitationAdminReader:
    """INTERIM (epic 10): stands in for invitations `InvitationAdminReader` until epic 16."""

    async def get_invitation(self, invitation_id: UUID) -> InvitationFacts | None:
        return None

    async def get_sender_history(self, sender_id: UUID) -> SenderInvitationHistory:
        return SenderInvitationHistory(
            sent_total=0,
            sent_last_30_days=0,
            reported_last_30_days=0,
            cooldown_until=None,
        )
