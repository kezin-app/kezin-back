from datetime import datetime
from uuid import UUID

from app.modules.invitations.domain.interfaces.repositories import InvitationRepository


class AcceptInvitationsOnJoinUseCase:
    """`participations.participation.joined` → every sent invitation of (event, user) becomes
    `accepted` (BRQ-07 4.6). Runs inside the subscriber's transaction; a second delivery finds
    no `sent` row."""

    def __init__(self, invitations: InvitationRepository) -> None:
        self._invitations = invitations

    async def execute(self, event_id: UUID, user_id: UUID, joined_at: datetime) -> int:
        return await self._invitations.accept_sent(
            event_id=event_id, recipient_id=user_id, decided_at=joined_at
        )
