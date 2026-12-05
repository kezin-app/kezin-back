"""Purge jobs (story 20-5; `notifications.md` §7). Cron is UTC: 22:00 UTC is 03:00 Almaty
(SPEC N-7). Story 20-14 appends the staff push-token purge."""

from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.use_cases.purge_expired_notifications import (
    PurgeExpiredNotificationsUseCase,
)
from app.modules.notifications.domain.rules.delivery import PURGE_EXPIRED_JOB_NAME

PURGE_EXPIRED_CRON: Final = "0 22 * * *"


def build_purge_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    return (purge_expired_job(deps),)


def purge_expired_job(deps: NotificationDeps) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await PurgeExpiredNotificationsUseCase(
            deps.notifications_for(session), deps.clock
        ).execute()

    return JobDefinition(name=PURGE_EXPIRED_JOB_NAME, handler=run, cron=PURGE_EXPIRED_CRON)
