"""Test factory for the events module: seeds an event in any state and audience.

`audience` is the event type (`public` shows in the feed, `private` does not). The factory writes
rows that satisfy every CHECK of `events.md` §2 for the requested state, so a story test names
only what it asserts on. Rows of other modules (organizer, category, city) are plain UUIDs: the
events tables hold no foreign key to them.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from geoalchemy2 import WKTElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.domain.enums import (
    ActorKind,
    CancelReasonCode,
    EventState,
    EventType,
    JoinPolicy,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventChangeModel,
    EventModel,
    EventPhotoModel,
    EventSaveModel,
    EventStateTransitionModel,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ALMATY_POINT = "POINT(76.9286 43.2567)"
DEFAULT_START = NOW + timedelta(days=3)

# Fields each state sets on top of the defaults; `ever_published` drafts and hidden events keep
# `first_published_at` because AD-16 forbids deleting them.
_REVIEW_REASONS = ["pilot"]


def point(wkt: str = ALMATY_POINT) -> WKTElement:
    return WKTElement(wkt, srid=4326)


def event_values(
    *,
    state: EventState | str = EventState.PUBLISHED,
    audience: EventType | str = EventType.PUBLIC,
    ever_published: bool | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """Column values of one `events` row; `overrides` win over every derived value."""
    state = EventState(state)
    audience = EventType(audience)
    start_at = overrides.get("start_at", DEFAULT_START)
    values: dict[str, Any] = {
        "id": uuid4(),
        "organizer_id": uuid4(),
        "client_draft_id": uuid4(),
        "type": audience.value,
        "state": state.value,
        "title": "Evening board games",
        "description": "Bring a favourite board game and meet new people in the city.",
        "category_id": uuid4(),
        "languages": ["ru"],
        "city_id": uuid4(),
        "start_at": start_at,
        "end_at": start_at + timedelta(hours=3),
        "location_address": "Abay Ave 10, Almaty",
        "location_point": point(),
        "capacity": 10,
        "join_policy": JoinPolicy.OPEN.value,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(_state_values(state, ever_published, values))
    values.update(overrides)
    return values


def _state_values(
    state: EventState, ever_published: bool | None, values: dict[str, Any]
) -> dict[str, Any]:
    published_at = NOW
    if state in (EventState.PUBLISHED, EventState.HIDDEN, EventState.COMPLETED):
        ever_published = True
    elif state is EventState.CANCELLED:
        ever_published = True if ever_published is None else ever_published
    ever_published = bool(ever_published)
    derived: dict[str, Any] = {}
    if ever_published:
        derived["first_published_at"] = published_at
        derived["published_at"] = published_at
    if state is EventState.UNDER_REVIEW:
        derived.update(
            review_reasons=_REVIEW_REASONS,
            review_round=1,
            review_requested_at=NOW,
            review_target_due_at=NOW + timedelta(hours=2),
            review_due_at=NOW + timedelta(hours=24),
        )
    elif state is EventState.DRAFT:
        derived["return_reason"] = "The description needs more detail."
    elif state is EventState.HIDDEN:
        derived["hidden_reason"] = "Hidden by a moderator."
    elif state is EventState.CANCELLED:
        derived.update(
            cancelled_at=NOW,
            cancel_reason_code=CancelReasonCode.ORGANIZER_CANNOT_ATTEND.value,
            cancelled_by=ActorKind.ORGANIZER.value,
            cancellation_counted=True,
        )
    elif state is EventState.COMPLETED:
        derived["completed_at"] = values["end_at"] + timedelta(hours=24)
    return derived


def make_event(**options: Any) -> EventModel:
    """An unsaved `EventModel`; see `event_values` for the options."""
    return EventModel(**event_values(**options))


def make_photo(
    event_id: UUID, position: int = 0, *, media_id: UUID | None = None, alt_text: str = "A table"
) -> EventPhotoModel:
    return EventPhotoModel(
        id=uuid4(),
        event_id=event_id,
        media_id=media_id or uuid4(),
        alt_text=alt_text,
        position=position,
    )


def make_change(event_id: UUID, **overrides: Any) -> EventChangeModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "event_id": event_id,
        "changed_fields": ["start_at"],
        "old_values": {"start_at": DEFAULT_START.isoformat()},
        "changed_at": NOW,
        "within_two_hours_of_start": False,
        "confirmed_count_at_change": 0,
    }
    values.update(overrides)
    return EventChangeModel(**values)


def make_transition(
    event_id: UUID, to_state: EventState, **overrides: Any
) -> EventStateTransitionModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "event_id": event_id,
        "from_state": None,
        "to_state": to_state.value,
        "actor_kind": ActorKind.ORGANIZER.value,
        "created_at": NOW,
    }
    values.update(overrides)
    return EventStateTransitionModel(**values)


async def seed_event(
    session: AsyncSession,
    *,
    photos: int = 0,
    saved_by: Sequence[UUID] = (),
    **options: Any,
) -> EventModel:
    """Insert an event, its photos (`photos` of them), saves and first transition, and flush."""
    event = make_event(**options)
    session.add(event)
    await session.flush()
    for position in range(photos):
        session.add(make_photo(event.id, position))
    for user_id in saved_by:
        session.add(EventSaveModel(user_id=user_id, event_id=event.id, created_at=NOW))
    session.add(make_transition(event.id, EventState(event.state)))
    await session.flush()
    return event
