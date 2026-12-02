from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.invitations.domain.events import (
    sender_restriction_applied_event,
    sender_restriction_lifted_event,
)
from app.modules.invitations.domain.interfaces.repositories import InvitationCooldownRepository


class ProjectSenderCooldownUseCase:
    """The cooldown projection (invitations.md §2, §6.2; BRQ-07 A6, R5, AC8; BRQ-13 A25, S2, S9;
    AD-17). Rows are created and ended only by reports events, idempotently by `decision_id`;
    several active rows may exist for one user. This module never ends a cooldown on its own."""

    def __init__(self, cooldowns: InvitationCooldownRepository, outbox: EventOutbox) -> None:
        self._cooldowns = cooldowns
        self._outbox = outbox

    async def apply(
        self,
        *,
        user_id: UUID,
        source: str,
        decision_id: UUID,
        applied_at: datetime,
        until: datetime,
        case_id: UUID | None,
    ) -> None:
        row = await self._cooldowns.create_if_absent(
            user_id=user_id,
            source=source,
            decision_id=decision_id,
            applied_at=applied_at,
            until=until,
            case_id=case_id,
        )
        if row is not None:
            await self._outbox.emit(
                sender_restriction_applied_event(
                    cooldown_id=row.id,
                    decision_id=decision_id,
                    user_id=user_id,
                    source=source,
                    until=until,
                    applied_at=applied_at,
                )
            )

    async def end(self, *, decision_id: UUID, lift_reason: str, ended_at: datetime) -> None:
        row = await self._cooldowns.end_by_decision(
            decision_id, lift_reason=lift_reason, ended_at=ended_at
        )
        if row is not None:
            await self._outbox.emit(
                sender_restriction_lifted_event(
                    cooldown_id=row.id,
                    decision_id=decision_id,
                    user_id=row.user_id,
                    lift_reason=lift_reason,
                    lifted_at=ended_at,
                )
            )
