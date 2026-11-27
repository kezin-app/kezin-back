"""Jobs users declares (users.md §7). The composition root builds them with their repositories
and `app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.jobs import JobDefinition
from app.modules.users.application.use_cases.expire_identity_flags import (
    ExpireIdentityFlagsUseCase,
)
from app.modules.users.domain.interfaces.repositories import IdentityFlagRepository

logger = logging.getLogger(__name__)

EXPIRE_IDENTITY_FLAGS_JOB_NAME: Final = "users.expire_identity_flags"
# Daily at 22:30 UTC (03:30 in Almaty).
EXPIRE_IDENTITY_FLAGS_CRON: Final = "30 22 * * *"


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def expire_identity_flags_job(
    repository_for: Callable[[AsyncSession], IdentityFlagRepository], *, clock: Clock = utc_now
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        expiry = await ExpireIdentityFlagsUseCase(
            repository_for(session), clock=_run_clock(clock, args)
        ).execute()
        logger.info(
            "users_identity_flags_expired flags_deleted=%s age_reviews_deleted=%s",
            expiry.flags_deleted,
            expiry.age_reviews_deleted,
        )

    return JobDefinition(
        name=EXPIRE_IDENTITY_FLAGS_JOB_NAME, handler=run, cron=EXPIRE_IDENTITY_FLAGS_CRON
    )
