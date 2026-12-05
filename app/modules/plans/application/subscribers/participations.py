"""Participant-side item reactions to `participations.*` events (story 18-2; `plans.md` §6.2;
plans-design.md "Projection rules").

Delivery is deduplicated by the platform inbox. Payload values arrive as JSON text, so ids are
parsed here; times are never taken from the payload (they come from `EventReader`). Mapping:
`join_request.created` pending; `join_request.approved` with outcome `waitlisted` waitlisted
(outcome `going` is left to `participation.joined`); `join_request.declined`, `cancelled`,
`expired` delete; `participation.joined` going; `participation.ended` delete (its `end_reason`
is a leave or removal only, never the event end: D-PLN-2); `waitlist.joined` waitlisted;
`waitlist.left`, `waitlist.closed` delete. `waitlist.promoted` has no subscriber: the promotion
arrives as `participation.joined`. `confirmation.confirmed` and `reset` have none (D-PLN-1).
The reminder reactions to `participation.joined` and `ended` live in `reminders.py`.
"""

from collections.abc import Callable, Mapping
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import participations_events as participations
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.use_cases.project_participant_item import (
    ParticipantItemSource,
    ProjectParticipantItemUseCase,
)
from app.modules.plans.domain.enums import PlanItemRelation

# `waitlist.joined` and `left` have plans as their only consumer, so the consumed-event
# placeholder `participations_events.py` does not declare them (`_events.md`).
WAITLIST_JOINED: Final = "participations.waitlist.joined"
WAITLIST_JOINED_VERSION: Final = 1
WAITLIST_LEFT: Final = "participations.waitlist.left"
WAITLIST_LEFT_VERSION: Final = 1

ITEM_ON_JOIN_REQUEST_CREATED_SUBSCRIBER: Final = "plans.participant_item_on_join_request_created"
ITEM_ON_JOIN_REQUEST_APPROVED_SUBSCRIBER: Final = "plans.participant_item_on_join_request_approved"
ITEM_ON_JOIN_REQUEST_DECLINED_SUBSCRIBER: Final = "plans.participant_item_on_join_request_declined"
ITEM_ON_JOIN_REQUEST_CANCELLED_SUBSCRIBER: Final = (
    "plans.participant_item_on_join_request_cancelled"
)
ITEM_ON_JOIN_REQUEST_EXPIRED_SUBSCRIBER: Final = "plans.participant_item_on_join_request_expired"
ITEM_ON_PARTICIPATION_JOINED_SUBSCRIBER: Final = "plans.participant_item_on_participation_joined"
ITEM_ON_PARTICIPATION_ENDED_SUBSCRIBER: Final = "plans.participant_item_on_participation_ended"
ITEM_ON_WAITLIST_JOINED_SUBSCRIBER: Final = "plans.participant_item_on_waitlist_joined"
ITEM_ON_WAITLIST_LEFT_SUBSCRIBER: Final = "plans.participant_item_on_waitlist_left"
ITEM_ON_WAITLIST_CLOSED_SUBSCRIBER: Final = "plans.participant_item_on_waitlist_closed"

SourceOf = Callable[[EventEnvelope], ParticipantItemSource | None]


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(str(payload[key]))


def _optional_uuid(payload: Mapping[str, Any], key: str) -> UUID | None:
    value = payload.get(key)
    return None if value is None else UUID(str(value))


def _request_source(relation: PlanItemRelation | None) -> SourceOf:
    """`join_request.*`: the request is the participation row, so `request_id` is the
    participation id."""

    def source_of(event: EventEnvelope) -> ParticipantItemSource:
        return ParticipantItemSource(
            user_id=_uuid(event.payload, "requester_id"),
            event_id=_uuid(event.payload, "event_id"),
            relation=relation,
            participation_id=_uuid(event.payload, "request_id"),
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=event.aggregate_seq,
        )

    return source_of


def _approved_source(event: EventEnvelope) -> ParticipantItemSource | None:
    """Only approve-while-full (outcome `waitlisted`) writes here (adversary F12)."""
    if event.payload.get("outcome") != "waitlisted":
        return None
    return _request_source(PlanItemRelation.WAITLISTED)(event)


def _participation_source(relation: PlanItemRelation | None) -> SourceOf:
    def source_of(event: EventEnvelope) -> ParticipantItemSource:
        return ParticipantItemSource(
            user_id=_uuid(event.payload, "user_id"),
            event_id=_uuid(event.payload, "event_id"),
            relation=relation,
            participation_id=_uuid(event.payload, "participation_id"),
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=event.aggregate_seq,
        )

    return source_of


def _waitlist_source(relation: PlanItemRelation | None) -> SourceOf:
    """`waitlist.*`: the aggregate is the waitlist entry. `request_id` (on `closed` only) names
    the approved request a priority entry belongs to; a plain entry has none."""

    def source_of(event: EventEnvelope) -> ParticipantItemSource:
        return ParticipantItemSource(
            user_id=_uuid(event.payload, "user_id"),
            event_id=_uuid(event.payload, "event_id"),
            relation=relation,
            participation_id=_optional_uuid(event.payload, "request_id"),
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=event.aggregate_seq,
        )

    return source_of


class _ParticipantItemSubscriber(Subscriber):
    """One reaction to one participations event; `source_of` reads its payload."""

    def __init__(
        self,
        deps: PlansDeps,
        *,
        name: str,
        event_name: str,
        event_version: int,
        source_of: SourceOf,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._deps = deps
        self._source_of = source_of

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        source = self._source_of(event)
        if source is None:
            return
        await ProjectParticipantItemUseCase(
            self._deps.items_for(session),
            self._deps.accounts_for(session),
            self._deps.events_for(session),
            self._deps.memberships_for(session),
            clock=self._deps.clock,
        ).execute(source)


_REACTIONS: Final[tuple[tuple[str, str, int, SourceOf], ...]] = (
    (
        ITEM_ON_JOIN_REQUEST_CREATED_SUBSCRIBER,
        participations.JOIN_REQUEST_CREATED,
        participations.JOIN_REQUEST_CREATED_VERSION,
        _request_source(PlanItemRelation.PENDING),
    ),
    (
        ITEM_ON_JOIN_REQUEST_APPROVED_SUBSCRIBER,
        participations.JOIN_REQUEST_APPROVED,
        participations.JOIN_REQUEST_APPROVED_VERSION,
        _approved_source,
    ),
    (
        ITEM_ON_JOIN_REQUEST_DECLINED_SUBSCRIBER,
        participations.JOIN_REQUEST_DECLINED,
        participations.JOIN_REQUEST_DECLINED_VERSION,
        _request_source(None),
    ),
    (
        ITEM_ON_JOIN_REQUEST_CANCELLED_SUBSCRIBER,
        participations.JOIN_REQUEST_CANCELLED,
        participations.JOIN_REQUEST_CANCELLED_VERSION,
        _request_source(None),
    ),
    (
        ITEM_ON_JOIN_REQUEST_EXPIRED_SUBSCRIBER,
        participations.JOIN_REQUEST_EXPIRED,
        participations.JOIN_REQUEST_EXPIRED_VERSION,
        _request_source(None),
    ),
    (
        ITEM_ON_PARTICIPATION_JOINED_SUBSCRIBER,
        participations.PARTICIPATION_JOINED,
        participations.PARTICIPATION_JOINED_VERSION,
        _participation_source(PlanItemRelation.GOING),
    ),
    (
        ITEM_ON_PARTICIPATION_ENDED_SUBSCRIBER,
        participations.PARTICIPATION_ENDED,
        participations.PARTICIPATION_ENDED_VERSION,
        _participation_source(None),
    ),
    (
        ITEM_ON_WAITLIST_JOINED_SUBSCRIBER,
        WAITLIST_JOINED,
        WAITLIST_JOINED_VERSION,
        _waitlist_source(PlanItemRelation.WAITLISTED),
    ),
    (
        ITEM_ON_WAITLIST_LEFT_SUBSCRIBER,
        WAITLIST_LEFT,
        WAITLIST_LEFT_VERSION,
        _waitlist_source(None),
    ),
    (
        ITEM_ON_WAITLIST_CLOSED_SUBSCRIBER,
        participations.WAITLIST_CLOSED,
        participations.WAITLIST_CLOSED_VERSION,
        _waitlist_source(None),
    ),
)


def build_participations_subscribers(deps: PlansDeps) -> tuple[Subscriber, ...]:
    """Participant-side item reactions to `participations.*` events (story 18-2)."""
    return tuple(
        _ParticipantItemSubscriber(
            deps, name=name, event_name=event_name, event_version=version, source_of=source_of
        )
        for name, event_name, version, source_of in _REACTIONS
    )
