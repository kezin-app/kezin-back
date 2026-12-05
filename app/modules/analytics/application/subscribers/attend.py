"""The server-side `attend` counter (CAP-3; BRQ-14 R13, A11, AC14; Q-ANALYTICS-1). The composition
root builds the subscribers and lists them in `build_subscribers()`. A repeated delivery of one
outbox row is skipped by the platform inbox, in the transaction of the counter change.

The payloads carry `user_id`; it is never read: a subscriber takes `event_id` and `is_author`
only, so no person reaches a use case, a row or a log line."""

import logging
from collections.abc import Callable
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendances_events import (
    RECORD_CREATED,
    RECORD_CREATED_VERSION,
    RECORD_REMOVED,
    RECORD_REMOVED_VERSION,
)
from app.common.contracts.event_facts import EventReader
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.analytics.application.use_cases.count_attend_on_record_created import (
    CountAttendOnRecordCreatedUseCase,
)
from app.modules.analytics.application.use_cases.count_attend_on_record_removed import (
    CountAttendOnRecordRemovedUseCase,
)
from app.modules.analytics.domain.interfaces.repositories import DailyCounterRepository

logger = logging.getLogger(__name__)

COUNT_ATTEND_ON_RECORD_CREATED_SUBSCRIBER: Final = "analytics.count_attend_on_record_created"
COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER: Final = "analytics.count_attend_on_record_removed"

CountersFor = Callable[[AsyncSession], DailyCounterRepository]
EventsFor = Callable[[AsyncSession], EventReader]


def _facts(event: EventEnvelope) -> tuple[UUID, bool]:
    """The two payload fields the counter needs; `user_id` is deliberately not read."""
    return UUID(str(event.payload["event_id"])), event.payload["is_author"] is True


class _CountAttendOnRecordCreatedSubscriber(Subscriber):
    name = COUNT_ATTEND_ON_RECORD_CREATED_SUBSCRIBER
    event_name = RECORD_CREATED
    event_version = RECORD_CREATED_VERSION

    def __init__(self, counters_for: CountersFor, events_for: EventsFor) -> None:
        self._counters_for = counters_for
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        event_id, is_author = _facts(event)
        counted = await CountAttendOnRecordCreatedUseCase(
            self._counters_for(session), self._events_for(session)
        ).execute(event_id, is_author=is_author)
        logger.info("analytics_attend_on_created outbox_id=%s counted=%s", event.outbox_id, counted)


class _CountAttendOnRecordRemovedSubscriber(Subscriber):
    name = COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER
    event_name = RECORD_REMOVED
    event_version = RECORD_REMOVED_VERSION

    def __init__(self, counters_for: CountersFor, events_for: EventsFor) -> None:
        self._counters_for = counters_for
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        event_id, is_author = _facts(event)
        outcome = await CountAttendOnRecordRemovedUseCase(
            self._counters_for(session), self._events_for(session)
        ).execute(event_id, is_author=is_author)
        logger.info(
            "analytics_attend_on_removed outbox_id=%s outcome=%s", event.outbox_id, outcome.value
        )


def attend_subscribers(counters_for: CountersFor, events_for: EventsFor) -> tuple[Subscriber, ...]:
    return (
        _CountAttendOnRecordCreatedSubscriber(counters_for, events_for),
        _CountAttendOnRecordRemovedSubscriber(counters_for, events_for),
    )
