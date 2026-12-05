from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.events.jobs import JobDefinition
from app.modules.invitations.application.use_cases.expire_links_at_start import (
    ExpireLinksAtStartUseCase,
)
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository

EXPIRE_LINKS_AT_START_JOB_NAME: Final = "invitations.expire_links_at_start"


def expire_links_at_start_job(
    *,
    links_for: Callable[[AsyncSession], PrivateLinkRepository],
    events_for: Callable[[AsyncSession], EventReader],
    clock: Clock = utc_now,
) -> JobDefinition:
    """On request, scheduled at the event's start; args `event_id` and `start_at` (the start the
    request was made for). The worker commits the session."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await ExpireLinksAtStartUseCase(events_for(session), links_for(session), clock).execute(
            UUID(str(args["event_id"])), datetime.fromisoformat(str(args["start_at"]))
        )

    return JobDefinition(name=EXPIRE_LINKS_AT_START_JOB_NAME, handler=run)
