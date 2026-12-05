"""The plans jobs (story 18-6; `plans.md` §7; plans-design.md "Reminders"; AD-5, AD-16).

`plans.send_reminder` is requested by the reminder scheduling of story 18-5 for each created or
moved reminder, at its `fire_at`; `plans.sweep_reminders` runs every minute as the safety net
for a run that was lost or late (Decision D-18). Both apply the same fire-time re-check
(`SendReminderUseCase`). Cron is UTC.
"""

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.events.jobs import JobDefinition
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.use_cases.collect_due_reminders import (
    CollectDueRemindersUseCase,
)
from app.modules.plans.application.use_cases.send_reminder import SendReminderUseCase
from app.modules.plans.domain.events import SEND_REMINDER_JOB_NAME, SWEEP_REMINDERS_JOB_NAME
from app.modules.plans.domain.rules.reminders import FireCheck

logger = logging.getLogger(__name__)

SWEEP_REMINDERS_CRON: Final = "* * * * *"


def _send_reminder(deps: PlansDeps, session: AsyncSession) -> SendReminderUseCase:
    return SendReminderUseCase(
        deps.reminders_for(session),
        deps.events_for(session),
        deps.memberships_for(session),
        deps.outbox_for(session),
        clock=deps.clock,
    )


def send_reminder_job(deps: PlansDeps) -> JobDefinition:
    """On request at the reminder's time, with args `reminder_id` and `fire_at` (text, UTC):
    the fire-time re-check, then `plans.reminder.due` and `sent`. The worker commits the
    session."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await _send_reminder(deps, session).execute(
            UUID(str(args["reminder_id"])), datetime.fromisoformat(str(args["fire_at"]))
        )

    return JobDefinition(name=SEND_REMINDER_JOB_NAME, handler=run)


def sweep_reminders_job(deps: PlansDeps) -> JobDefinition:
    """Every minute: cancels the reminders more than 15 minutes late and sends the due ones that
    pass the re-check. The listing transaction is committed first; each due reminder is then
    checked in a session of its own, committed on its own, so one failing reminder never undoes
    another and the next run retries it."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        tick = args.get("timestamp")
        now = deps.clock() if tick is None else datetime.fromtimestamp(int(tick), tz=UTC)
        due = await CollectDueRemindersUseCase(deps.reminders_for(session)).execute(now)
        await session.commit()
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(f"{SWEEP_REMINDERS_JOB_NAME} needs an engine session")
        session_maker = async_sessionmaker(engine, expire_on_commit=False)
        sent = failed = 0
        for reminder in due:
            try:
                async with session_maker() as item_session:
                    check = await _send_reminder(deps, item_session).execute(
                        reminder.id, reminder.fire_at
                    )
                    await item_session.commit()
                sent += 1 if check is FireCheck.DUE else 0
            except Exception:
                failed += 1
                logger.exception("plans_reminder_sweep_failed reminder_id=%s", reminder.id)
        logger.info("plans_reminders_swept due=%s sent=%s failed=%s", len(due), sent, failed)

    return JobDefinition(name=SWEEP_REMINDERS_JOB_NAME, handler=run, cron=SWEEP_REMINDERS_CRON)


def build_plans_jobs(deps: PlansDeps) -> tuple[JobDefinition, ...]:
    """Every job of the module, called once from `build_module_jobs()`."""
    return (send_reminder_job(deps), sweep_reminders_job(deps))
