"""Reminder scheduling reactions (story 18-5; `plans.md` §6.2, §7; plans-design.md "Reminders";
`_lifecycle.md` T4, T7, T8).

`participation.joined` schedules the r24 and r2 reminders; `events.event.changed` and
`events.event.published` with `is_resume` re-request them from the current `EventReader` start;
`participation.ended` and `events.event.cancelled` cancel them; `users.user.deleted` deletes
them. Delivery is deduplicated by the platform inbox. Only ids (and the `is_resume` flag) are
read from the payloads: event times always come from `EventReader`. The item reactions to the
same events live in `participations.py` and `events.py`; the send job is story 18-6.
"""

from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import events_events, users_events
from app.common.contracts import participations_events as participations
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.use_cases.cancel_event_reminders import (
    CancelEventRemindersUseCase,
)
from app.modules.plans.application.use_cases.cancel_user_reminders import (
    CancelUserRemindersUseCase,
)
from app.modules.plans.application.use_cases.erase_user_reminders import (
    EraseUserRemindersUseCase,
)
from app.modules.plans.application.use_cases.reschedule_event_reminders import (
    RescheduleEventRemindersUseCase,
)
from app.modules.plans.application.use_cases.schedule_reminders import ScheduleRemindersUseCase

SCHEDULE_ON_JOINED_SUBSCRIBER: Final = "plans.schedule_reminders_on_participation_joined"
CANCEL_ON_ENDED_SUBSCRIBER: Final = "plans.cancel_reminders_on_participation_ended"
RESCHEDULE_ON_CHANGED_SUBSCRIBER: Final = "plans.reschedule_reminders_on_event_changed"
RESCHEDULE_ON_RESUMED_SUBSCRIBER: Final = "plans.reschedule_reminders_on_event_resumed"
CANCEL_ON_CANCELLED_SUBSCRIBER: Final = "plans.cancel_reminders_on_event_cancelled"
ERASE_ON_USER_DELETED_SUBSCRIBER: Final = "plans.erase_reminders_on_user_deleted"


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(str(payload[key]))


class _ReminderSubscriber(Subscriber):
    def __init__(self, deps: PlansDeps) -> None:
        self._deps = deps


class _ScheduleOnJoinedSubscriber(_ReminderSubscriber):
    name = SCHEDULE_ON_JOINED_SUBSCRIBER
    event_name = participations.PARTICIPATION_JOINED
    event_version = participations.PARTICIPATION_JOINED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await ScheduleRemindersUseCase(
            self._deps.items_for(session),
            self._deps.reminders_for(session),
            self._deps.accounts_for(session),
            self._deps.events_for(session),
            self._deps.memberships_for(session),
            self._deps.outbox_for(session),
            clock=self._deps.clock,
        ).execute(_uuid(event.payload, "user_id"), _uuid(event.payload, "event_id"))


class _CancelOnEndedSubscriber(_ReminderSubscriber):
    name = CANCEL_ON_ENDED_SUBSCRIBER
    event_name = participations.PARTICIPATION_ENDED
    event_version = participations.PARTICIPATION_ENDED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await CancelUserRemindersUseCase(
            self._deps.items_for(session),
            self._deps.reminders_for(session),
            self._deps.memberships_for(session),
            clock=self._deps.clock,
        ).execute(_uuid(event.payload, "user_id"), _uuid(event.payload, "event_id"))


class _RescheduleSubscriber(_ReminderSubscriber):
    async def _reschedule(
        self, event: EventEnvelope, session: AsyncSession, *, rerequest: bool
    ) -> None:
        await RescheduleEventRemindersUseCase(
            self._deps.items_for(session),
            self._deps.reminders_for(session),
            self._deps.accounts_for(session),
            self._deps.events_for(session),
            self._deps.memberships_for(session),
            self._deps.outbox_for(session),
            clock=self._deps.clock,
        ).execute(_uuid(event.payload, "event_id"), rerequest=rerequest)


class _RescheduleOnChangedSubscriber(_RescheduleSubscriber):
    name = RESCHEDULE_ON_CHANGED_SUBSCRIBER
    event_name = events_events.EVENT_CHANGED
    event_version = events_events.EVENT_CHANGED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await self._reschedule(event, session, rerequest=False)


class _RescheduleOnResumedSubscriber(_RescheduleSubscriber):
    """Only a resume (`is_resume`, `_lifecycle.md` T7) has going participants to remind; a first
    publication has none."""

    name = RESCHEDULE_ON_RESUMED_SUBSCRIBER
    event_name = events_events.EVENT_PUBLISHED
    event_version = events_events.EVENT_PUBLISHED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        if event.payload.get("is_resume") is not True:
            return
        await self._reschedule(event, session, rerequest=True)


class _CancelOnCancelledSubscriber(_ReminderSubscriber):
    name = CANCEL_ON_CANCELLED_SUBSCRIBER
    event_name = events_events.EVENT_CANCELLED
    event_version = events_events.EVENT_CANCELLED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await CancelEventRemindersUseCase(
            self._deps.items_for(session), self._deps.reminders_for(session), clock=self._deps.clock
        ).execute(_uuid(event.payload, "event_id"))


class _EraseOnUserDeletedSubscriber(_ReminderSubscriber):
    name = ERASE_ON_USER_DELETED_SUBSCRIBER
    event_name = users_events.USER_DELETED
    event_version = users_events.USER_DELETED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await EraseUserRemindersUseCase(self._deps.reminders_for(session)).execute(
            _uuid(event.payload, "user_id")
        )


def build_reminders_subscribers(deps: PlansDeps) -> tuple[Subscriber, ...]:
    """Reminder scheduling reactions (story 18-5)."""
    return (
        _ScheduleOnJoinedSubscriber(deps),
        _CancelOnEndedSubscriber(deps),
        _RescheduleOnChangedSubscriber(deps),
        _RescheduleOnResumedSubscriber(deps),
        _CancelOnCancelledSubscriber(deps),
        _EraseOnUserDeletedSubscriber(deps),
    )
