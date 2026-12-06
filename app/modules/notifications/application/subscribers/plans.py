"""Plan reminder reactions (story 20-9; `notifications.md` §6.2; BRQ-10 R1, R4, A7, AC3; BRQ-08
R4, R5, A7). Each subscriber calls one use case on the delivery's session; the platform inbox
makes a redelivery a no-op. Payload values arrive as JSON text."""

from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.plans_events import REMINDER_DUE, REMINDER_DUE_VERSION
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.subscribers._creation import creation_for
from app.modules.notifications.application.use_cases.notify_plan_reminder import (
    NotifyPlanReminderUseCase,
)

NOTIFY_PLAN_REMINDER_SUBSCRIBER: Final = "notifications.notify_plan_reminder"


def build_plans_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (_ReminderDueSubscriber(deps),)


class _ReminderDueSubscriber(Subscriber):
    """`plans.reminder.due` -> N6 (r24) or N7 (r2) to the participant."""

    name = NOTIFY_PLAN_REMINDER_SUBSCRIBER
    event_name = REMINDER_DUE
    event_version = REMINDER_DUE_VERSION

    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        payload = event.payload
        await NotifyPlanReminderUseCase(
            creation_for(deps, session), deps.events_for(session)
        ).execute(
            source_outbox_id=event.outbox_id,
            user_id=UUID(str(payload["user_id"])),
            event_id=UUID(str(payload["event_id"])),
            kind=str(payload["kind"]),
        )
