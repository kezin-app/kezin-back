"""Check-off reminder job (story 20-11; `notifications.md` §7). Cron is UTC (SPEC N-7)."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps, creation_ports
from app.modules.notifications.application.use_cases.fire_check_off_reminders import (
    FireCheckOffRemindersUseCase,
)
from app.modules.notifications.domain.rules.check_off import (
    FIRE_CHECK_OFF_REMINDERS_CRON,
    FIRE_CHECK_OFF_REMINDERS_JOB_NAME,
)


def build_check_off_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    return (fire_check_off_reminders_job(deps),)


def fire_check_off_reminders_job(deps: NotificationDeps) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await FireCheckOffRemindersUseCase(
            deps.check_off_schedules_for(session),
            deps.events_for(session),
            deps.memberships_for(session),
            deps.attendance_for(session),
            creation_ports(deps, session),
            deps.clock,
        ).execute()

    return JobDefinition(
        name=FIRE_CHECK_OFF_REMINDERS_JOB_NAME,
        handler=run,
        cron=FIRE_CHECK_OFF_REMINDERS_CRON,
    )
