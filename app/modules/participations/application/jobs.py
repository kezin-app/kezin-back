from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.use_cases.promote_waitlist import (
    PromoteWaitlistUseCase,
)
from app.modules.participations.domain.events import PROMOTE_WAITLIST_JOB_NAME
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


def promote_waitlist_job(
    *,
    participations_for: Callable[[AsyncSession], ParticipationRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    """On request, with arg `event_id`; requested by every use case that frees a seat and by a
    capacity increase. The worker commits the session."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await PromoteWaitlistUseCase(
            participations_for(session), outbox_for(session), clock
        ).execute(UUID(str(args["event_id"])))

    return JobDefinition(name=PROMOTE_WAITLIST_JOB_NAME, handler=run)
