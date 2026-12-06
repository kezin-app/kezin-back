"""Staff alert and incident notice jobs (story 20-12). All run on request only (no cron)."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.use_cases.deliver_incident_notice_batch import (
    DeliverIncidentNoticeBatchUseCase,
)
from app.modules.notifications.application.use_cases.send_staff_alert_email import (
    SendStaffAlertEmailUseCase,
)
from app.modules.notifications.application.use_cases.send_staff_web_push import (
    SendStaffWebPushUseCase,
)
from app.modules.notifications.domain.rules.incident_notices import (
    DELIVER_INCIDENT_NOTICE_BATCH_JOB_NAME,
)
from app.modules.notifications.domain.rules.staff_alerts import (
    SEND_STAFF_ALERT_EMAIL_JOB_NAME,
    SEND_STAFF_WEB_PUSH_JOB_NAME,
)


def build_staff_alerts_jobs(deps: NotificationDeps) -> tuple[JobDefinition, ...]:
    return (
        send_staff_alert_email_job(deps),
        deliver_incident_notice_batch_job(deps),
        send_staff_web_push_job(deps),
    )


def send_staff_alert_email_job(deps: NotificationDeps) -> JobDefinition:
    """On request from a new staff alert; args `alert_id`."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await SendStaffAlertEmailUseCase(
            deps.staff_alerts_for(session),
            deps.accounts_for(session),
            deps.staff_credentials_for(session),
            deps.email,
            deps.clock,
        ).execute(UUID(str(args["alert_id"])))

    return JobDefinition(name=SEND_STAFF_ALERT_EMAIL_JOB_NAME, handler=run)


def deliver_incident_notice_batch_job(deps: NotificationDeps) -> JobDefinition:
    """On request from an incident notice; args `notice_id`, `incident_id`, `user_ids`,
    `channels` and, for SMS, `texts`."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        texts = args.get("texts") or {}
        await DeliverIncidentNoticeBatchUseCase(
            deps.notifications_for(session),
            deps.accounts_for(session),
            deps.identities_for(session),
            deps.sms,
            deps.outbox_for(session),
            deps.clock,
        ).execute(
            UUID(str(args["notice_id"])),
            [UUID(str(user_id)) for user_id in args["user_ids"]],
            [str(channel) for channel in args["channels"]],
            {str(language): str(text) for language, text in texts.items()},
        )

    return JobDefinition(name=DELIVER_INCIDENT_NOTICE_BATCH_JOB_NAME, handler=run)


def send_staff_web_push_job(deps: NotificationDeps) -> JobDefinition:
    """On request from a new `case_deadline_80` alert; args `alert_id` (story 20-14)."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await SendStaffWebPushUseCase(
            deps.staff_alerts_for(session),
            deps.staff_push_tokens_for(session),
            deps.accounts_for(session),
            deps.staff_credentials_for(session),
            deps.push,
            deps.push_token_cipher,
        ).execute(UUID(str(args["alert_id"])))

    return JobDefinition(name=SEND_STAFF_WEB_PUSH_JOB_NAME, handler=run)
