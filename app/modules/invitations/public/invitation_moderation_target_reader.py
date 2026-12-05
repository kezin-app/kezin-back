from uuid import UUID

from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.modules.invitations.domain.interfaces.repositories import InvitationRepository

INVITATION = "invitation"
TITLE = "Invitation"


class InvitationsModerationTargetReader:
    """`ModerationTargetReader` for the type `invitation` (D-I7; BRQ-07 R10, S4 step 4; BRQ-11
    A13). The snapshot is found only for the delivered invitation's own recipient (the one who
    reports it); a guest, the sender, another user, a missing and an undelivered invitation give
    None. The owner of the target is the sender. No text of the invitation exists to copy: the
    snapshot holds ids and the creation time."""

    supported_types: frozenset[str] = frozenset({INVITATION})

    def __init__(self, invitations: InvitationRepository) -> None:
        self._invitations = invitations

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        if target_type != INVITATION or viewer_id is None:
            return None
        invitation = await self._invitations.get(target_id)
        if invitation is None or not invitation.delivered or invitation.recipient_id != viewer_id:
            return None
        return ModerationTargetSnapshot(
            target_type=INVITATION,
            target_id=invitation.id,
            owner_user_id=invitation.sender_id,
            title=TITLE,
            payload={
                "invitation_id": str(invitation.id),
                "event_id": str(invitation.event_id),
                "sender_id": str(invitation.sender_id),
                "recipient_id": str(invitation.recipient_id),
                "created_at": invitation.created_at.isoformat(),
            },
            media_ids=(),
            is_removed=False,
        )
