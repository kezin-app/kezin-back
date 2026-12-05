from uuid import UUID

from app.modules.invitations.domain.interfaces.repositories import InvitationRepository


class WithholdBlockedInvitationsUseCase:
    """`blocks.block.created` → pending invitations from the blocked user to the blocker become
    `delivered = false`: never shown or pushed, still counted in the sender's quota, so the block
    never shows (BRQ-07 A7, AC9; BRQ-11 R6; D-17)."""

    def __init__(self, invitations: InvitationRepository) -> None:
        self._invitations = invitations

    async def execute(self, blocker_id: UUID, blocked_id: UUID) -> int:
        return await self._invitations.mark_undelivered(
            sender_id=blocked_id, recipient_id=blocker_id
        )
