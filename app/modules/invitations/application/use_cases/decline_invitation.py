from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.invitations.domain.enums import InvitationStatus
from app.modules.invitations.domain.exceptions import (
    InvitationNotActiveError,
    InvitationNotFoundError,
)
from app.modules.invitations.domain.interfaces.repositories import InvitationRepository, UnitOfWork


class DeclineInvitationUseCase:
    """`invitations_decline_invitation` (BRQ-07 S4 step 3, R9, AC13). Silent: the sender is never
    told. Another user's or an undelivered invitation is INVITATION_NOT_FOUND; one already
    decided is INVITATION_NOT_ACTIVE."""

    def __init__(
        self, invitations: InvitationRepository, unit_of_work: UnitOfWork, clock: Clock = utc_now
    ) -> None:
        self._invitations = invitations
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, invitation_id: UUID) -> None:
        invitation = await self._invitations.get_received(invitation_id, user_id)
        if invitation is None:
            raise InvitationNotFoundError
        if invitation.status is not InvitationStatus.SENT:
            raise InvitationNotActiveError
        await self._invitations.mark_declined(invitation.id, self._clock())
        await self._unit_of_work.commit()
