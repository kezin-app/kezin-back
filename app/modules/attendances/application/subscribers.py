"""Event subscribers attendances declares (attendances.md §6; CAP-3). The composition root builds
them and lists them in `build_subscribers()`. A repeated delivery of one outbox row is skipped by
the platform inbox (keyed on `outbox_id` and the subscriber name); the use cases are idempotent
for a second outbox row with the same facts (a resume)."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.event_facts import EventReader
from app.common.contracts.events_events import (
    EVENT_CANCELLED,
    EVENT_CANCELLED_VERSION,
    EVENT_CHANGED,
    EVENT_CHANGED_VERSION,
    EVENT_PUBLISHED,
    EVENT_PUBLISHED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.attendances.application.use_cases.cancel_on_event_cancelled import (
    CancelOnEventCancelledUseCase,
)
from app.modules.attendances.application.use_cases.refresh_state_on_changed import (
    RefreshStateOnChangedUseCase,
)
from app.modules.attendances.application.use_cases.upsert_state_on_published import (
    UpsertStateOnPublishedUseCase,
)
from app.modules.attendances.domain.interfaces.repositories import AttendanceEventStateRepository

logger = logging.getLogger(__name__)

UPSERT_STATE_ON_PUBLISHED_SUBSCRIBER: Final = "attendances.upsert_state_on_published"
REFRESH_STATE_ON_CHANGED_SUBSCRIBER: Final = "attendances.refresh_state_on_changed"
CANCEL_ON_EVENT_CANCELLED_SUBSCRIBER: Final = "attendances.cancel_on_event_cancelled"

StatesFor = Callable[[AsyncSession], AttendanceEventStateRepository]
EventsFor = Callable[[AsyncSession], EventReader]
OutboxFor = Callable[[AsyncSession], EventOutbox]


def _event_id(event: EventEnvelope) -> UUID:
    return UUID(str(event.payload["event_id"]))


class _UpsertStateOnPublishedSubscriber(Subscriber):
    name = UPSERT_STATE_ON_PUBLISHED_SUBSCRIBER
    event_name = EVENT_PUBLISHED
    event_version = EVENT_PUBLISHED_VERSION

    def __init__(self, states_for: StatesFor, events_for: EventsFor, outbox_for: OutboxFor) -> None:
        self._states_for = states_for
        self._events_for = events_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        requested = await UpsertStateOnPublishedUseCase(
            self._states_for(session), self._events_for(session), self._outbox_for(session)
        ).execute(_event_id(event))
        logger.info(
            "attendances_state_on_published outbox_id=%s jobs_requested=%s",
            event.outbox_id,
            requested,
        )


class _RefreshStateOnChangedSubscriber(Subscriber):
    name = REFRESH_STATE_ON_CHANGED_SUBSCRIBER
    event_name = EVENT_CHANGED
    event_version = EVENT_CHANGED_VERSION

    def __init__(self, states_for: StatesFor, events_for: EventsFor, outbox_for: OutboxFor) -> None:
        self._states_for = states_for
        self._events_for = events_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        requested = await RefreshStateOnChangedUseCase(
            self._states_for(session), self._events_for(session), self._outbox_for(session)
        ).execute(_event_id(event))
        logger.info(
            "attendances_state_on_changed outbox_id=%s jobs_requested=%s",
            event.outbox_id,
            requested,
        )


class _CancelOnEventCancelledSubscriber(Subscriber):
    name = CANCEL_ON_EVENT_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    def __init__(self, states_for: StatesFor, events_for: EventsFor) -> None:
        self._states_for = states_for
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        cancelled = await CancelOnEventCancelledUseCase(
            self._states_for(session), self._events_for(session)
        ).execute(_event_id(event), datetime.fromisoformat(str(event.payload["cancelled_at"])))
        logger.info(
            "attendances_state_on_cancelled outbox_id=%s cancelled=%s", event.outbox_id, cancelled
        )


def event_lifecycle_subscribers(
    states_for: StatesFor, events_for: EventsFor, outbox_for: OutboxFor
) -> tuple[Subscriber, ...]:
    return (
        _UpsertStateOnPublishedSubscriber(states_for, events_for, outbox_for),
        _RefreshStateOnChangedSubscriber(states_for, events_for, outbox_for),
        _CancelOnEventCancelledSubscriber(states_for, events_for),
    )
