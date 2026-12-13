"""Report, decision and complaint reactions (story 20-10; `notifications.md` §2, §6.2; BRQ-10 R1,
R7, R8, A10, AC11, AC14; BRQ-11 S4, S5, A1, R2; BRQ-07 A6; BRQ-13 A25; BRQ-02 S3). Each
subscriber calls one use case on the delivery's session; the platform inbox makes a redelivery a
no-op. Every row goes through the creation pipeline, which drops erased users. Payload values
arrive as JSON text."""

import logging
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.reports_events import (
    AUTOMATED_DECISION_APPLIED,
    AUTOMATED_DECISION_APPLIED_VERSION,
    AUTOMATED_DECISION_LIFTED,
    AUTOMATED_DECISION_LIFTED_VERSION,
    CASE_CREATED,
    CASE_CREATED_VERSION,
    CASE_STATUS_CHANGED,
    CASE_STATUS_CHANGED_VERSION,
    MODERATION_ACTION_APPLIED,
    MODERATION_ACTION_APPLIED_VERSION,
    MODERATION_ACTION_REVERTED,
    MODERATION_ACTION_REVERTED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.mappers.report_notice_mapper import (
    automated_decision_applied_draft,
    automated_decision_lifted_draft,
    case_received_draft,
    case_status_draft,
    guest_case_email,
    moderation_decision_draft,
    moderation_reverted_draft,
)
from app.modules.notifications.application.use_cases.create_report_notice import (
    CreateReportNoticeUseCase,
)
from app.modules.notifications.application.use_cases.notify_case_status import (
    NotifyCaseStatusUseCase,
)

logger = logging.getLogger(__name__)

NOTIFY_CASE_RECEIVED_SUBSCRIBER: Final = "notifications.notify_case_received"
NOTIFY_CASE_STATUS_SUBSCRIBER: Final = "notifications.notify_case_status"
NOTIFY_MODERATION_DECISION_SUBSCRIBER: Final = "notifications.notify_moderation_decision"
NOTIFY_MODERATION_REVERTED_SUBSCRIBER: Final = "notifications.notify_moderation_reverted"
NOTIFY_AUTOMATED_DECISION_APPLIED_SUBSCRIBER: Final = (
    "notifications.notify_automated_decision_applied"
)
NOTIFY_AUTOMATED_DECISION_LIFTED_SUBSCRIBER: Final = (
    "notifications.notify_automated_decision_lifted"
)


def build_reports_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (
        _CaseReceivedSubscriber(deps),
        _CaseStatusSubscriber(deps),
        _ModerationDecisionSubscriber(deps),
        _ModerationRevertedSubscriber(deps),
        _AutomatedDecisionAppliedSubscriber(deps),
        _AutomatedDecisionLiftedSubscriber(deps),
    )


class _ReportsSubscriber(Subscriber):
    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    def _notices(self, session: AsyncSession) -> CreateReportNoticeUseCase:
        deps = self._deps
        return CreateReportNoticeUseCase(
            deps.notifications_for(session),
            deps.settings_for(session),
            deps.accounts_for(session),
            deps.blocks_for(session),
            deps.outbox_for(session),
            deps.clock,
        )

    def _log_created(self, event: EventEnvelope, created: int) -> None:
        logger.info(
            "notifications_report_notice subscriber=%s outbox_id=%s created=%s",
            self.name,
            event.outbox_id,
            created,
        )


class _CaseReceivedSubscriber(_ReportsSubscriber):
    """`reports.case.created` -> N10 `received` to the reporter only."""

    name = NOTIFY_CASE_RECEIVED_SUBSCRIBER
    event_name = CASE_CREATED
    event_version = CASE_CREATED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            case_received_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, len(created))


class _CaseStatusSubscriber(_ReportsSubscriber):
    """`reports.case.status_changed` -> N10 to the reporter and the notified subject; an e-mail
    for a guest complaint."""

    name = NOTIFY_CASE_STATUS_SUBSCRIBER
    event_name = CASE_STATUS_CHANGED
    event_version = CASE_STATUS_CHANGED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        emails = await NotifyCaseStatusUseCase(
            deps.notifications_for(session),
            deps.settings_for(session),
            deps.accounts_for(session),
            deps.blocks_for(session),
            deps.outbox_for(session),
            deps.email,
            deps.clock,
        ).execute(
            case_status_draft(event.payload, event.outbox_id),
            guest_case_email(event.payload),
        )
        logger.info(
            "notifications_case_status outbox_id=%s status=%s guest_email_sent=%s",
            event.outbox_id,
            event.payload["status"],
            emails,
        )


class _ModerationDecisionSubscriber(_ReportsSubscriber):
    """`reports.moderation_action.applied` v3 -> N11 to the subject with the appeal target."""

    name = NOTIFY_MODERATION_DECISION_SUBSCRIBER
    event_name = MODERATION_ACTION_APPLIED
    event_version = MODERATION_ACTION_APPLIED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            moderation_decision_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, len(created))


class _ModerationRevertedSubscriber(_ReportsSubscriber):
    """`reports.moderation_action.reverted` v2 -> N11 "restriction lifted" or "decision
    reversed" (BRQ-13 A10)."""

    name = NOTIFY_MODERATION_REVERTED_SUBSCRIBER
    event_name = MODERATION_ACTION_REVERTED
    event_version = MODERATION_ACTION_REVERTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            moderation_reverted_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, len(created))


class _AutomatedDecisionAppliedSubscriber(_ReportsSubscriber):
    """`reports.automated_decision.applied` -> N11 with Appeal."""

    name = NOTIFY_AUTOMATED_DECISION_APPLIED_SUBSCRIBER
    event_name = AUTOMATED_DECISION_APPLIED
    event_version = AUTOMATED_DECISION_APPLIED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            automated_decision_applied_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, len(created))


class _AutomatedDecisionLiftedSubscriber(_ReportsSubscriber):
    """`reports.automated_decision.lifted` v2 -> N11 "restriction lifted"."""

    name = NOTIFY_AUTOMATED_DECISION_LIFTED_SUBSCRIBER
    event_name = AUTOMATED_DECISION_LIFTED
    event_version = AUTOMATED_DECISION_LIFTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            automated_decision_lifted_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, len(created))
