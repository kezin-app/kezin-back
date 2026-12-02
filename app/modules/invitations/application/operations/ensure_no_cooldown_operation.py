from datetime import datetime
from uuid import UUID

from app.modules.invitations.domain.exceptions import InvitationCooldownActiveError
from app.modules.invitations.domain.interfaces.repositories import InvitationCooldownRepository


async def ensure_no_cooldown(
    cooldowns: InvitationCooldownRepository, user_id: UUID, now: datetime
) -> None:
    """INVITATION_COOLDOWN_ACTIVE with `blocked_until` = the latest `until` while any projection
    row is active and in the future (BRQ-07 A6, AC8)."""
    active = await cooldowns.get_latest_active(user_id, now)
    if active is not None:
        raise InvitationCooldownActiveError(active.until)
