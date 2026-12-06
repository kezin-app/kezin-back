"""Weekly marketing job (story 20-11; `notifications.md` §7). Cron is UTC (SPEC N-7)."""

from collections.abc import Mapping
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps, creation_ports
from app.modules.notifications.application.use_cases.send_marketing_recommendations import (
    SendMarketingRecommendationsUseCase,
)
from app.modules.notifications.domain.rules.marketing import (
    OFFSET_ARG,
    SEND_MARKETING_RECOMMENDATIONS_CRON,
    SEND_MARKETING_RECOMMENDATIONS_JOB_NAME,
    WEEK_ARG,
    week_start,
)


def build_marketing_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    return (send_marketing_recommendations_job(deps),)


def send_marketing_recommendations_job(deps: NotificationDeps) -> JobDefinition:
    """Periodic run: the first page of the week. A full page requests the next one with the
    same `week` and the next `offset`."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        week = (
            date.fromisoformat(str(args[WEEK_ARG]))
            if args.get(WEEK_ARG)
            else week_start(deps.clock())
        )
        await SendMarketingRecommendationsUseCase(
            deps.consents_for(session),
            deps.accounts_for(session),
            deps.events_for(session),
            deps.memberships_for(session),
            deps.notifications_for(session),
            creation_ports(deps, session),
            deps.outbox_for(session),
            deps.clock,
        ).execute(week=week, offset=int(args.get(OFFSET_ARG, 0)))

    return JobDefinition(
        name=SEND_MARKETING_RECOMMENDATIONS_JOB_NAME,
        handler=run,
        cron=SEND_MARKETING_RECOMMENDATIONS_CRON,
    )
