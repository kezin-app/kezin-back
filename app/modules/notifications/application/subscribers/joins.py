"""Reactions to the participations module's events (story 20-8; `notifications.md` §6.2; BRQ-10
R1, A7; BRQ-05 S2, S4, AC11, A7; Decision Q-PARTICIPATIONS-10).

Each subscriber calls one use case on the delivery's session; the platform inbox makes a
redelivery a no-op. Payload values arrive as JSON text."""

from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.participations_events import (
    JOIN_REQUEST_APPROVED,
    JOIN_REQUEST_APPROVED_VERSION,
    JOIN_REQUEST_CREATED,
    JOIN_REQUEST_CREATED_VERSION,
    JOIN_REQUEST_DECLINED,
    JOIN_REQUEST_DECLINED_VERSION,
    PARTICIPATION_ENDED,
    PARTICIPATION_ENDED_VERSION,
    WAITLIST_CLOSED,
    WAITLIST_CLOSED_VERSION,
    WAITLIST_PROMOTED,
    WAITLIST_PROMOTED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps, creation_ports
from app.modules.notifications.application.use_cases.notify_join_request_decided import (
    NotifyJoinRequestDecidedUseCase,
)
from app.modules.notifications.application.use_cases.notify_join_request_received import (
    NotifyJoinRequestReceivedUseCase,
)
from app.modules.notifications.application.use_cases.notify_seat_lost import NotifySeatLostUseCase
from app.modules.notifications.application.use_cases.notify_waitlist_promoted import (
    NotifyWaitlistPromotedUseCase,
)
from app.modules.notifications.domain.enums import NotificationVariant
from app.modules.notifications.domain.rules.event_reactions import (
    EVENT_STARTED_CLOSE_REASON,
    RELEASED_END_REASON,
)

NOTIFY_JOIN_REQUEST_CREATED_SUBSCRIBER: Final = "notifications.notify_join_request_created"
NOTIFY_JOIN_REQUEST_APPROVED_SUBSCRIBER: Final = "notifications.notify_join_request_approved"
NOTIFY_JOIN_REQUEST_DECLINED_SUBSCRIBER: Final = "notifications.notify_join_request_declined"
NOTIFY_WAITLIST_PROMOTED_SUBSCRIBER: Final = "notifications.notify_waitlist_promoted"
NOTIFY_SEAT_RELEASED_SUBSCRIBER: Final = "notifications.notify_seat_released"
NOTIFY_NO_SEAT_AT_START_SUBSCRIBER: Final = "notifications.notify_no_seat_at_start"


def build_joins_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (
        _JoinRequestCreatedSubscriber(deps),
        _JoinRequestApprovedSubscriber(deps),
        _JoinRequestDeclinedSubscriber(deps),
        _WaitlistPromotedSubscriber(deps),
        _SeatReleasedSubscriber(deps),
        _NoSeatAtStartSubscriber(deps),
    )


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(str(payload[key]))


class _JoinReaction(Subscriber):
    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    def _decided(self, session: AsyncSession) -> NotifyJoinRequestDecidedUseCase:
        return NotifyJoinRequestDecidedUseCase(
            creation_ports(self._deps, session), self._deps.events_for(session)
        )

    def _seat_lost(self, session: AsyncSession) -> NotifySeatLostUseCase:
        return NotifySeatLostUseCase(
            creation_ports(self._deps, session), self._deps.events_for(session)
        )


class _JoinRequestCreatedSubscriber(_JoinReaction):
    """`participations.join_request.created` -> N1 to the organizer, held at night."""

    name = NOTIFY_JOIN_REQUEST_CREATED_SUBSCRIBER
    event_name = JOIN_REQUEST_CREATED
    event_version = JOIN_REQUEST_CREATED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await NotifyJoinRequestReceivedUseCase(creation_ports(self._deps, session)).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            event_title=str(payload["event_title"]),
            organizer_id=_uuid(payload, "organizer_id"),
        )


class _JoinRequestApprovedSubscriber(_JoinReaction):
    """`participations.join_request.approved` -> N2 `approved` to the requester."""

    name = NOTIFY_JOIN_REQUEST_APPROVED_SUBSCRIBER
    event_name = JOIN_REQUEST_APPROVED
    event_version = JOIN_REQUEST_APPROVED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await self._decided(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            request_id=_uuid(payload, "request_id"),
            requester_id=_uuid(payload, "requester_id"),
            approved=True,
        )


class _JoinRequestDeclinedSubscriber(_JoinReaction):
    """`participations.join_request.declined` -> N2 `declined` to the requester."""

    name = NOTIFY_JOIN_REQUEST_DECLINED_SUBSCRIBER
    event_name = JOIN_REQUEST_DECLINED
    event_version = JOIN_REQUEST_DECLINED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await self._decided(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            request_id=_uuid(payload, "request_id"),
            requester_id=_uuid(payload, "requester_id"),
            approved=False,
        )


class _WaitlistPromotedSubscriber(_JoinReaction):
    """`participations.waitlist.promoted` -> N3 to the user, always delivered."""

    name = NOTIFY_WAITLIST_PROMOTED_SUBSCRIBER
    event_name = WAITLIST_PROMOTED
    event_version = WAITLIST_PROMOTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await NotifyWaitlistPromotedUseCase(
            creation_ports(self._deps, session), self._deps.events_for(session)
        ).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            user_id=_uuid(payload, "user_id"),
        )


class _SeatReleasedSubscriber(_JoinReaction):
    """`participations.participation.ended` with `end_reason = released` -> N5 `seat_released`.
    Every other end reason is the user's own or a moderation step with its own notice."""

    name = NOTIFY_SEAT_RELEASED_SUBSCRIBER
    event_name = PARTICIPATION_ENDED
    event_version = PARTICIPATION_ENDED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if payload["end_reason"] != RELEASED_END_REASON:
            return
        await self._seat_lost(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            user_id=_uuid(payload, "user_id"),
            variant=NotificationVariant.SEAT_RELEASED,
        )


class _NoSeatAtStartSubscriber(_JoinReaction):
    """`participations.waitlist.closed` with `reason = event_started` -> N5 `no_seat_at_start`.
    A close because the event was cancelled creates nothing: N5 from `events.event.cancelled`
    already reached the waitlisted users."""

    name = NOTIFY_NO_SEAT_AT_START_SUBSCRIBER
    event_name = WAITLIST_CLOSED
    event_version = WAITLIST_CLOSED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if payload["reason"] != EVENT_STARTED_CLOSE_REASON:
            return
        await self._seat_lost(session).execute(
            source_outbox_id=event.outbox_id,
            event_id=_uuid(payload, "event_id"),
            user_id=_uuid(payload, "user_id"),
            variant=NotificationVariant.NO_SEAT_AT_START,
        )
