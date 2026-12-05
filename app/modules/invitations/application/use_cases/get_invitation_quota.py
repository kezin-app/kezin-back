from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.localization.service import translate
from app.modules.invitations.application.dto import CooldownDto, QuotaDto
from app.modules.invitations.domain.interfaces.repositories import (
    InvitationCooldownRepository,
    InvitationRepository,
)
from app.modules.invitations.domain.rules.daily_quota import (
    DAILY_LIMIT,
    next_reset,
    remaining,
    sender_local_date,
)


class GetInvitationQuotaUseCase:
    """`invitations_get_quota` (BRQ-07 R5, A6, AC8): the daily figures and the caller's own
    cooldown (the one with the latest `until`) with the decision id the Appeal action needs."""

    def __init__(
        self,
        invitations: InvitationRepository,
        cooldowns: InvitationCooldownRepository,
        clock: Clock = utc_now,
    ) -> None:
        self._invitations = invitations
        self._cooldowns = cooldowns
        self._clock = clock

    async def execute(self, user_id: UUID) -> QuotaDto:
        now = self._clock()
        sent = await self._invitations.count_sent_on(user_id, sender_local_date(now))
        active = await self._cooldowns.get_latest_active(user_id, now)
        cooldown = (
            None
            if active is None
            else CooldownDto(
                cooldown_id=active.id,
                decision_id=active.decision_id,
                source=active.source.value,
                reason=translate(f"invitation_cooldown_reason_{active.source.value}"),
                applied_at=active.applied_at,
                until=active.until,
                appealable=True,
            )
        )
        return QuotaDto(
            daily_limit=DAILY_LIMIT,
            sent_today=sent,
            remaining_today=remaining(sent),
            resets_at=next_reset(now),
            cooldown=cooldown,
        )
