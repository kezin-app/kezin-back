from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.participations.domain.enums import LiftReason, RestrictionSource
from app.modules.participations.domain.events import (
    restriction_applied_event,
    restriction_lifted_event,
)
from app.modules.participations.domain.interfaces.repositories import ReliabilityRepository


class ProjectRestrictionUseCase:
    """The approval-only restriction projection (participations.md §2, §6.2; BRQ-02 S3 steps
    2-5, R5; BRQ-05 A3, R10; BRQ-11 S4, A10, AC8, AC9; BRQ-13 S2; AD-17). Rows are created and
    ended only by reports events, idempotently by `decision_id`; several active rows may exist
    for one user. This module never ends a restriction on its own and runs no expiry job."""

    def __init__(self, reliability: ReliabilityRepository, outbox: EventOutbox) -> None:
        self._reliability = reliability
        self._outbox = outbox

    async def apply(
        self,
        *,
        user_id: UUID,
        source: RestrictionSource,
        decision_id: UUID,
        reason_code: str,
        metric_percent: int | None,
        applied_at: datetime,
        ends_at: datetime | None,
        case_id: UUID | None,
    ) -> None:
        restriction = await self._reliability.create_restriction_if_absent(
            user_id=user_id,
            source=source,
            decision_id=decision_id,
            reason_code=reason_code,
            metric_percent=metric_percent,
            applied_at=applied_at,
            ends_at=ends_at,
            case_id=case_id,
        )
        if restriction is not None:
            await self._outbox.emit(restriction_applied_event(restriction))

    async def lift(
        self, *, decision_id: UUID, lift_reason: LiftReason, lifted_at: datetime
    ) -> None:
        restriction = await self._reliability.lift_restriction(
            decision_id, lift_reason=lift_reason, lifted_at=lifted_at
        )
        if restriction is not None:
            await self._outbox.emit(
                restriction_lifted_event(restriction, lift_reason=lift_reason, lifted_at=lifted_at)
            )
