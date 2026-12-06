"""Reactions to the events module's lifecycle events (story 20-8; `notifications.md` §6.2,
`_lifecycle.md` T1-T8; BRQ-10 R1, A3; BRQ-04 S3.2, S4.2, S5.5, R8, A17, A20; BRQ-13 A6).

Each subscriber calls one use case on the delivery's session; the platform inbox makes a
redelivery a no-op, and the caller commits the rows with the inbox row. Payload values arrive as
JSON text. Fan-out audiences come from the payload snapshots, never from a later read (AD-4)."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.events_events import (
    EVENT_CANCELLED,
    EVENT_CANCELLED_VERSION,
    EVENT_CHANGED,
    EVENT_CHANGED_VERSION,
    EVENT_HIDDEN,
    EVENT_HIDDEN_VERSION,
    EVENT_PHOTO_REMOVED,
    EVENT_PHOTO_REMOVED_VERSION,
    EVENT_PLACE_HOURS_CONFLICT_DETECTED,
    EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION,
    EVENT_PUBLISHED,
    EVENT_PUBLISHED_VERSION,
    EVENT_REVIEW_DECLINED,
    EVENT_REVIEW_DECLINED_VERSION,
    EVENT_REVIEW_REQUESTED,
    EVENT_REVIEW_REQUESTED_VERSION,
    EVENT_UNPUBLISHED,
    EVENT_UNPUBLISHED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps, creation_ports
from app.modules.notifications.application.use_cases.arm_check_off_schedule import (
    ArmCheckOffScheduleUseCase,
)
from app.modules.notifications.application.use_cases.cancel_check_off_schedule import (
    CancelCheckOffScheduleUseCase,
)
from app.modules.notifications.application.use_cases.notify_event_changed import (
    NotifyEventChangedUseCase,
)
from app.modules.notifications.application.use_cases.notify_event_status import (
    NotifyEventStatusUseCase,
)
from app.modules.notifications.application.use_cases.notify_event_stopped import (
    NotifyEventStoppedUseCase,
)
from app.modules.notifications.domain.enums import NotificationVariant
from app.modules.notifications.domain.rules.event_reactions import (
    NOTIFIED_HIDE_KINDS,
    NOTIFIED_UNPUBLISH_STATE,
    REVIEWED_PUBLISH_VIAS,
)

NOTIFY_EVENT_PUBLISHED_SUBSCRIBER: Final = "notifications.notify_event_published"
ARM_CHECK_OFF_ON_PUBLISHED_SUBSCRIBER: Final = "notifications.arm_check_off_on_published"
NOTIFY_EVENT_REVIEW_REQUESTED_SUBSCRIBER: Final = "notifications.notify_event_review_requested"
NOTIFY_EVENT_REVIEW_DECLINED_SUBSCRIBER: Final = "notifications.notify_event_review_declined"
NOTIFY_EVENT_CHANGED_SUBSCRIBER: Final = "notifications.notify_event_changed"
ARM_CHECK_OFF_ON_CHANGED_SUBSCRIBER: Final = "notifications.arm_check_off_on_changed"
NOTIFY_EVENT_HIDDEN_SUBSCRIBER: Final = "notifications.notify_event_hidden"
NOTIFY_EVENT_UNPUBLISHED_SUBSCRIBER: Final = "notifications.notify_event_unpublished"
NOTIFY_EVENT_CANCELLED_SUBSCRIBER: Final = "notifications.notify_event_cancelled"
CANCEL_CHECK_OFF_ON_CANCELLED_SUBSCRIBER: Final = "notifications.cancel_check_off_on_cancelled"
NOTIFY_PLACE_HOURS_CONFLICT_SUBSCRIBER: Final = "notifications.notify_place_hours_conflict"
NOTIFY_EVENT_PHOTO_REMOVED_SUBSCRIBER: Final = "notifications.notify_event_photo_removed"


def build_events_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (
        _EventPublishedSubscriber(deps),
        _ArmCheckOffOnPublishedSubscriber(deps),
        _EventReviewRequestedSubscriber(deps),
        _EventReviewDeclinedSubscriber(deps),
        _EventChangedSubscriber(deps),
        _ArmCheckOffOnChangedSubscriber(deps),
        _EventHiddenSubscriber(deps),
        _EventUnpublishedSubscriber(deps),
        _EventCancelledSubscriber(deps),
        _CancelCheckOffOnCancelledSubscriber(deps),
        _PlaceHoursConflictSubscriber(deps),
        _EventPhotoRemovedSubscriber(deps),
    )


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(str(payload[key]))


def _uuids(payload: Mapping[str, Any], key: str) -> list[UUID]:
    return [UUID(str(value)) for value in payload.get(key) or ()]


def _instant(payload: Mapping[str, Any], key: str) -> datetime:
    value = payload[key]
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


class _EventReaction(Subscriber):
    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    def _status(self, session: AsyncSession) -> NotifyEventStatusUseCase:
        return NotifyEventStatusUseCase(
            creation_ports(self._deps, session), self._deps.events_for(session)
        )

    def _stopped(self, session: AsyncSession) -> NotifyEventStoppedUseCase:
        return NotifyEventStoppedUseCase(
            creation_ports(self._deps, session), self._deps.events_for(session)
        )

    def _arm(self, session: AsyncSession) -> ArmCheckOffScheduleUseCase:
        return ArmCheckOffScheduleUseCase(
            self._deps.check_off_schedules_for(session), self._deps.clock
        )


class _EventPublishedSubscriber(_EventReaction):
    """`events.event.published` -> N8 `published` to the organizer after a review (via
    `review_approved` or `auto_approved`); a direct publication, a resume by the owner and the
    like tell nothing."""

    name = NOTIFY_EVENT_PUBLISHED_SUBSCRIBER
    event_name = EVENT_PUBLISHED
    event_version = EVENT_PUBLISHED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if payload["via"] not in REVIEWED_PUBLISH_VIAS:
            return
        await self._status(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            organizer_id=_uuid(payload, "organizer_id"),
            variant=NotificationVariant.PUBLISHED,
            title=str(payload["title"]),
        )


class _ArmCheckOffOnPublishedSubscriber(_EventReaction):
    """`events.event.published` -> the N15 schedule at `end_at`; a resume re-arms it."""

    name = ARM_CHECK_OFF_ON_PUBLISHED_SUBSCRIBER
    event_name = EVENT_PUBLISHED
    event_version = EVENT_PUBLISHED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await self._arm(session).execute(
            event_id=_uuid(payload, "event_id"),
            organizer_id=_uuid(payload, "organizer_id"),
            end_at=_instant(payload, "end_at"),
        )


class _EventReviewRequestedSubscriber(_EventReaction):
    """`events.event.review_requested` -> N8 `under_review`."""

    name = NOTIFY_EVENT_REVIEW_REQUESTED_SUBSCRIBER
    event_name = EVENT_REVIEW_REQUESTED
    event_version = EVENT_REVIEW_REQUESTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await self._status(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            organizer_id=_uuid(payload, "organizer_id"),
            variant=NotificationVariant.UNDER_REVIEW,
            title=str(payload["title"]),
        )


class _EventReviewDeclinedSubscriber(_EventReaction):
    """`events.event.review_declined` -> N8 `declined` with the rule code (BRQ-04 S4.2)."""

    name = NOTIFY_EVENT_REVIEW_DECLINED_SUBSCRIBER
    event_name = EVENT_REVIEW_DECLINED
    event_version = EVENT_REVIEW_DECLINED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        rule_code = payload.get("rule_code")
        await self._status(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            organizer_id=_uuid(payload, "organizer_id"),
            variant=NotificationVariant.DECLINED,
            rule_code=None if rule_code is None else str(rule_code),
        )


class _EventChangedSubscriber(_EventReaction):
    """`events.event.changed` -> N4 to the snapshot audience, merged within 10 minutes."""

    name = NOTIFY_EVENT_CHANGED_SUBSCRIBER
    event_name = EVENT_CHANGED
    event_version = EVENT_CHANGED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await NotifyEventChangedUseCase(
            creation_ports(self._deps, session), self._deps.events_for(session)
        ).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            event_type=payload["type"],
            schedule_or_place_changed=bool(payload["schedule_or_place_changed"]),
            changed_fields=[str(field) for field in payload.get("changed_fields") or ()],
            old=payload.get("old") or {},
            new=payload.get("new") or {},
            joined_user_ids=_uuids(payload, "joined_user_ids"),
            waitlisted_user_ids=_uuids(payload, "waitlisted_user_ids"),
        )


class _ArmCheckOffOnChangedSubscriber(_EventReaction):
    """`events.event.changed` -> the N15 schedule moves to the new `end_at`. An edit that leaves
    the end alone does not touch the schedule, so a closed one (`skipped`) stays closed."""

    name = ARM_CHECK_OFF_ON_CHANGED_SUBSCRIBER
    event_name = EVENT_CHANGED
    event_version = EVENT_CHANGED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if "end_at" not in (payload.get("changed_fields") or ()):
            return
        await self._arm(session).execute(
            event_id=_uuid(payload, "event_id"),
            organizer_id=_uuid(payload, "organizer_id"),
            end_at=_instant(payload["new"], "end_at"),
        )


class _EventHiddenSubscriber(_EventReaction):
    """`events.event.hidden` -> N5 `no_longer_available` for a moderator hide or a removal."""

    name = NOTIFY_EVENT_HIDDEN_SUBSCRIBER
    event_name = EVENT_HIDDEN
    event_version = EVENT_HIDDEN_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if payload["reason_kind"] not in NOTIFIED_HIDE_KINDS:
            return
        await self._stopped(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            variant=NotificationVariant.NO_LONGER_AVAILABLE,
            joined_user_ids=_uuids(payload, "joined_user_ids"),
            waitlisted_user_ids=_uuids(payload, "waitlisted_user_ids"),
        )


class _EventUnpublishedSubscriber(_EventReaction):
    """`events.event.unpublished` -> N5 `unpublished` when the event was published."""

    name = NOTIFY_EVENT_UNPUBLISHED_SUBSCRIBER
    event_name = EVENT_UNPUBLISHED
    event_version = EVENT_UNPUBLISHED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if payload["previous_state"] != NOTIFIED_UNPUBLISH_STATE:
            return
        await self._stopped(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            variant=NotificationVariant.UNPUBLISHED,
            joined_user_ids=_uuids(payload, "joined_user_ids"),
            waitlisted_user_ids=_uuids(payload, "waitlisted_user_ids"),
        )


class _EventCancelledSubscriber(_EventReaction):
    """`events.event.cancelled` -> N5 `cancelled` to joined and waitlisted users."""

    name = NOTIFY_EVENT_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await self._stopped(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            variant=NotificationVariant.CANCELLED,
            joined_user_ids=_uuids(payload, "joined_user_ids"),
            waitlisted_user_ids=_uuids(payload, "waitlisted_user_ids"),
        )


class _CancelCheckOffOnCancelledSubscriber(_EventReaction):
    """`events.event.cancelled` -> the N15 schedule is cancelled."""

    name = CANCEL_CHECK_OFF_ON_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await CancelCheckOffScheduleUseCase(
            self._deps.check_off_schedules_for(session), self._deps.clock
        ).execute(event_id=_uuid(event.payload, "event_id"))


class _PlaceHoursConflictSubscriber(_EventReaction):
    """`events.event.place_hours_conflict_detected` -> N8 `place_hours_changed`."""

    name = NOTIFY_PLACE_HOURS_CONFLICT_SUBSCRIBER
    event_name = EVENT_PLACE_HOURS_CONFLICT_DETECTED
    event_version = EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await self._status(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            organizer_id=_uuid(payload, "organizer_id"),
            variant=NotificationVariant.PLACE_HOURS_CHANGED,
        )


class _EventPhotoRemovedSubscriber(_EventReaction):
    """`events.event.photo_removed` -> N8 `photo_removed`."""

    name = NOTIFY_EVENT_PHOTO_REMOVED_SUBSCRIBER
    event_name = EVENT_PHOTO_REMOVED
    event_version = EVENT_PHOTO_REMOVED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await self._status(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            organizer_id=_uuid(payload, "organizer_id"),
            variant=NotificationVariant.PHOTO_REMOVED,
        )
