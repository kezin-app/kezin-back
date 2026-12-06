"""Delivery jobs (story 20-5; `notifications.md` §7). Cron is UTC (SPEC N-7). The release job
runs every minute, which covers the 08:00 Almaty slot (03:00 UTC) and catches up after it."""

from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.use_cases.dispatch_notification import (
    DispatchNotificationUseCase,
)
from app.modules.notifications.application.use_cases.release_quiet_hours import (
    ReleaseQuietHoursUseCase,
)
from app.modules.notifications.application.use_cases.retry_deliveries import (
    RetryDeliveriesUseCase,
)
from app.modules.notifications.domain.rules.delivery import (
    DISPATCH_JOB_NAME,
    EXCLUDED_SESSION_ARG,
    RELEASE_QUIET_HOURS_JOB_NAME,
    RETRY_DELIVERIES_JOB_NAME,
)

EVERY_MINUTE: Final = "* * * * *"


def build_delivery_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    return (dispatch_job(deps), retry_deliveries_job(deps), release_quiet_hours_job(deps))


def dispatch_job(deps: NotificationDeps) -> JobDefinition:
    """On request from the creation pipeline or the release; args `notification_id` and, for
    N13, `excluded_session_id` (story 20-7)."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await DispatchNotificationUseCase(
            deps.notifications_for(session),
            deps.deliveries_for(session),
            deps.push_tokens_for(session),
            deps.accounts_for(session),
            deps.push,
            deps.push_token_cipher,
            deps.clock,
        ).execute(
            UUID(str(args["notification_id"])),
            _optional_uuid(args.get(EXCLUDED_SESSION_ARG)),
        )

    return JobDefinition(name=DISPATCH_JOB_NAME, handler=run)


def retry_deliveries_job(deps: NotificationDeps) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await RetryDeliveriesUseCase(
            deps.notifications_for(session),
            deps.deliveries_for(session),
            deps.push_tokens_for(session),
            deps.push,
            deps.push_token_cipher,
            deps.clock,
        ).execute()

    return JobDefinition(name=RETRY_DELIVERIES_JOB_NAME, handler=run, cron=EVERY_MINUTE)


def release_quiet_hours_job(deps: NotificationDeps) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await ReleaseQuietHoursUseCase(
            deps.notifications_for(session),
            deps.attendance_for(session),
            deps.outbox_for(session),
            deps.clock,
        ).execute()

    return JobDefinition(name=RELEASE_QUIET_HOURS_JOB_NAME, handler=run, cron=EVERY_MINUTE)


def _optional_uuid(value: object) -> UUID | None:
    return None if value is None else UUID(str(value))
