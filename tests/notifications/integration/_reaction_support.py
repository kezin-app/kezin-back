"""Helpers of the producer-consumer tests of story 20-9: run the real worker with the notification
subscribers and jobs on the integration database, and read the rows it wrote."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.common.clock import Clock
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.subscribers import build_notification_subscribers
from app.modules.notifications.domain.rules.quiet_hours import ALMATY
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationModel,
)
from tests.outbox_harness import OutboxHarness


def today_at(hour: int) -> Clock:
    """A clock fixed at `hour`:00 Asia/Almaty today, so quiet hours do not depend on the run."""
    now = datetime.now(ALMATY).replace(hour=hour, minute=0, second=0, microsecond=0)
    instant = now.astimezone(UTC)
    return lambda: instant


NOON = today_at(12)
NIGHT = today_at(23)


def deliver(settings: Any, *, clock: Clock = NOON) -> list[NotificationModel]:
    """Run the real worker until the outbox is idle with the notification subscribers and jobs
    only; returns every notification row."""
    deps = replace(build_notification_deps(build_event_registry()), clock=clock)

    async def run() -> list[NotificationModel]:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_notification_subscribers(deps),
            jobs=build_notification_jobs(deps),
        ) as harness:
            await harness.run_until_idle()
            async with harness.session_maker() as session:
                return list(await session.scalars(select(NotificationModel)))

    return asyncio.run(run())


def of_user(rows: list[NotificationModel], user_id: UUID) -> list[NotificationModel]:
    return [row for row in rows if row.user_id == user_id]
