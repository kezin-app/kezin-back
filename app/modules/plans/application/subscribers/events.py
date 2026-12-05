"""Organizer-side item reactions to `events.event.*` and the erasure cleanup on
`users.user.deleted` (story 18-3; `plans.md` §6.2; plans-design.md "Projection rules").

Delivery is deduplicated by the platform inbox. Payload values arrive as JSON text, so ids and
times are parsed here; event times are never taken from the payload (they come from
`EventReader`). `events.event.hidden` and `unpublished` have no subscriber: a frozen event keeps
its items (AD-16 T5, T6). The reminder reactions to the same events live in `reminders.py`.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import events_events, users_events
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.use_cases.delete_organizer_item import (
    DeleteOrganizerItemUseCase,
)
from app.modules.plans.application.use_cases.erase_user_items import EraseUserItemsUseCase
from app.modules.plans.application.use_cases.mark_event_cancelled import (
    MarkEventCancelledUseCase,
)
from app.modules.plans.application.use_cases.refresh_event_times import (
    RefreshEventTimesUseCase,
)
from app.modules.plans.application.use_cases.upsert_organizer_item import (
    OrganizerItemSource,
    UpsertOrganizerItemUseCase,
)

ORGANIZER_ITEM_ON_PUBLISHED_SUBSCRIBER: Final = "plans.organizer_item_on_event_published"
ORGANIZER_ITEM_ON_REVIEW_REQUESTED_SUBSCRIBER: Final = (
    "plans.organizer_item_on_event_review_requested"
)
ORGANIZER_ITEM_ON_REVIEW_DECLINED_SUBSCRIBER: Final = (
    "plans.organizer_item_on_event_review_declined"
)
DELETE_ORGANIZER_ITEM_ON_DELETED_SUBSCRIBER: Final = "plans.delete_organizer_item_on_event_deleted"
REFRESH_TIMES_ON_CHANGED_SUBSCRIBER: Final = "plans.refresh_item_times_on_event_changed"
MARK_CANCELLED_ON_CANCELLED_SUBSCRIBER: Final = "plans.mark_items_cancelled_on_event_cancelled"
ERASE_ITEMS_ON_USER_DELETED_SUBSCRIBER: Final = "plans.erase_items_on_user_deleted"


def _uuid(value: object) -> UUID:
    return UUID(str(value))


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


def _organizer_source(event: EventEnvelope) -> OrganizerItemSource:
    return OrganizerItemSource(
        event_id=_uuid(event.payload["event_id"]),
        organizer_id=_uuid(event.payload["organizer_id"]),
        aggregate_seq=event.aggregate_seq,
    )


class _UpsertOrganizerItemSubscriber(Subscriber):
    """Shared effect of published (first publication or resume), review_requested and
    review_declined: the Organizer's item exists and shows the live event state."""

    def __init__(self, deps: PlansDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await UpsertOrganizerItemUseCase(
            self._deps.items_for(session),
            self._deps.accounts_for(session),
            self._deps.events_for(session),
            clock=self._deps.clock,
        ).execute(_organizer_source(event))


class _OrganizerItemOnPublishedSubscriber(_UpsertOrganizerItemSubscriber):
    name = ORGANIZER_ITEM_ON_PUBLISHED_SUBSCRIBER
    event_name = events_events.EVENT_PUBLISHED
    event_version = events_events.EVENT_PUBLISHED_VERSION


class _OrganizerItemOnReviewRequestedSubscriber(_UpsertOrganizerItemSubscriber):
    name = ORGANIZER_ITEM_ON_REVIEW_REQUESTED_SUBSCRIBER
    event_name = events_events.EVENT_REVIEW_REQUESTED
    event_version = events_events.EVENT_REVIEW_REQUESTED_VERSION


class _OrganizerItemOnReviewDeclinedSubscriber(_UpsertOrganizerItemSubscriber):
    name = ORGANIZER_ITEM_ON_REVIEW_DECLINED_SUBSCRIBER
    event_name = events_events.EVENT_REVIEW_DECLINED
    event_version = events_events.EVENT_REVIEW_DECLINED_VERSION


class _DeleteOrganizerItemOnDeletedSubscriber(Subscriber):
    name = DELETE_ORGANIZER_ITEM_ON_DELETED_SUBSCRIBER
    event_name = events_events.EVENT_DELETED
    event_version = events_events.EVENT_DELETED_VERSION

    def __init__(self, deps: PlansDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await DeleteOrganizerItemUseCase(self._deps.items_for(session)).execute(
            _organizer_source(event)
        )


class _RefreshTimesOnChangedSubscriber(Subscriber):
    name = REFRESH_TIMES_ON_CHANGED_SUBSCRIBER
    event_name = events_events.EVENT_CHANGED
    event_version = events_events.EVENT_CHANGED_VERSION

    def __init__(self, deps: PlansDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await RefreshEventTimesUseCase(
            self._deps.items_for(session), self._deps.events_for(session), clock=self._deps.clock
        ).execute(_uuid(event.payload["event_id"]))


class _MarkCancelledOnCancelledSubscriber(Subscriber):
    name = MARK_CANCELLED_ON_CANCELLED_SUBSCRIBER
    event_name = events_events.EVENT_CANCELLED
    event_version = events_events.EVENT_CANCELLED_VERSION

    def __init__(self, deps: PlansDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await MarkEventCancelledUseCase(
            self._deps.items_for(session), clock=self._deps.clock
        ).execute(_uuid(event.payload["event_id"]), _time(event.payload["cancelled_at"]))


class _EraseItemsOnUserDeletedSubscriber(Subscriber):
    name = ERASE_ITEMS_ON_USER_DELETED_SUBSCRIBER
    event_name = users_events.USER_DELETED
    event_version = users_events.USER_DELETED_VERSION

    def __init__(self, deps: PlansDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await EraseUserItemsUseCase(self._deps.items_for(session)).execute(
            _uuid(event.payload["user_id"])
        )


def build_events_subscribers(deps: PlansDeps) -> tuple[Subscriber, ...]:
    """Organizer-side item reactions to `events.event.*` and the item cleanup on
    `users.user.deleted` (story 18-3)."""
    return (
        _OrganizerItemOnPublishedSubscriber(deps),
        _OrganizerItemOnReviewRequestedSubscriber(deps),
        _OrganizerItemOnReviewDeclinedSubscriber(deps),
        _DeleteOrganizerItemOnDeletedSubscriber(deps),
        _RefreshTimesOnChangedSubscriber(deps),
        _MarkCancelledOnCancelledSubscriber(deps),
        _EraseItemsOnUserDeletedSubscriber(deps),
    )
