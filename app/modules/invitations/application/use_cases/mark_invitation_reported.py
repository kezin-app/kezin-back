from datetime import datetime
from uuid import UUID

from app.modules.invitations.domain.interfaces.repositories import InvitationRepository


class MarkInvitationReportedUseCase:
    """`reports.case.created` for target type `invitation` → the invitation becomes `reported`,
    hidden for the invitee, with the case id and the report time (BRQ-07 S4 step 4, R10, AC12).
    The sender is never told; the first case wins; a second delivery changes nothing."""

    def __init__(self, invitations: InvitationRepository) -> None:
        self._invitations = invitations

    async def execute(self, invitation_id: UUID, case_id: UUID, reported_at: datetime) -> bool:
        return await self._invitations.mark_reported(
            invitation_id, case_id=case_id, decided_at=reported_at
        )
