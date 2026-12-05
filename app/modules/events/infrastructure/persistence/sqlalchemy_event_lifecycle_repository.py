from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from geoalchemy2 import Geometry, WKTElement
from sqlalchemy import cast, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.expression import ColumnElement

from app.modules.events.domain.entities import (
    Event,
    EventCancellation,
    EventChange,
    EventCost,
    EventPhoto,
    EventRestriction,
    EventStateTransition,
    GeoPoint,
    MeetingPoint,
    StateColumns,
)
from app.modules.events.domain.enums import (
    ActorKind,
    CancelReasonCode,
    EventLanguage,
    EventState,
    EventType,
    JoinPolicy,
    RestrictionGender,
    RestrictionJustification,
    ReviewReason,
    SkillLevel,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventChangeModel,
    EventModel,
    EventPhotoModel,
    EventStateTransitionModel,
)

SRID = 4326
STATE_COLUMN_NAMES = frozenset(StateColumns.__annotations__)


def _wkt(point: GeoPoint) -> WKTElement:
    return WKTElement(f"POINT({point.longitude} {point.latitude})", srid=SRID)


def _geometry(column: Any) -> ColumnElement[Any]:
    return cast(column, Geometry())


def _coordinates(column: Any, label: str) -> tuple[Any, Any]:
    geometry = _geometry(column)
    return (
        func.ST_Y(geometry).label(f"{label}_lat"),
        func.ST_X(geometry).label(f"{label}_lng"),
    )


def _event_select() -> Any:
    location_lat, location_lng = _coordinates(EventModel.location_point, "location")
    meeting_lat, meeting_lng = _coordinates(EventModel.meeting_point_point, "meeting")
    return select(EventModel, location_lat, location_lng, meeting_lat, meeting_lng)


def _restriction(model: EventModel) -> EventRestriction | None:
    if (
        model.restriction_age_min is None
        and model.restriction_age_max is None
        and model.restriction_gender is None
    ):
        return None
    return EventRestriction(
        age_min=model.restriction_age_min,
        age_max=model.restriction_age_max,
        gender=None
        if model.restriction_gender is None
        else RestrictionGender(model.restriction_gender),
        justification=None
        if model.restriction_justification is None
        else RestrictionJustification(model.restriction_justification),
    )


def _cost(model: EventModel) -> EventCost | None:
    if model.cost_amount_kzt is None or model.cost_covers is None:
        return None
    return EventCost(
        amount_kzt=model.cost_amount_kzt, covers=model.cost_covers, how_paid=model.cost_how_paid
    )


def _meeting_point(model: EventModel, lat: float | None, lng: float | None) -> MeetingPoint | None:
    if model.meeting_point_address is None or lat is None or lng is None:
        return None
    return MeetingPoint(
        address=model.meeting_point_address,
        point=GeoPoint(latitude=float(lat), longitude=float(lng)),
        note=model.meeting_point_note,
    )


def _cancellation(model: EventModel) -> EventCancellation | None:
    if model.cancelled_at is None or model.cancel_reason_code is None:
        return None
    return EventCancellation(
        cancelled_at=model.cancelled_at,
        reason_code=CancelReasonCode(model.cancel_reason_code),
        reason_text=model.cancel_reason_text,
        cancelled_by=ActorKind(model.cancelled_by or ActorKind.ORGANIZER.value),
        counted=model.cancellation_counted,
    )


def _to_event(row: Any) -> Event:
    model: EventModel = row[0]
    return Event(
        id=model.id,
        organizer_id=model.organizer_id,
        client_draft_id=model.client_draft_id,
        type=EventType(model.type),
        state=EventState(model.state),
        title=model.title,
        description=model.description,
        category_id=model.category_id,
        languages=tuple(EventLanguage(value) for value in model.languages),
        city_id=model.city_id,
        district_id=model.district_id,
        start_at=model.start_at,
        end_at=model.end_at,
        location_place_id=model.location_place_id,
        location_address=model.location_address,
        location_point=GeoPoint(
            latitude=float(row.location_lat), longitude=float(row.location_lng)
        ),
        meeting_point=_meeting_point(model, row.meeting_lat, row.meeting_lng),
        capacity=model.capacity,
        join_policy=JoinPolicy(model.join_policy),
        join_policy_adjusted=model.join_policy_adjusted,
        restriction=_restriction(model),
        skill_level=None if model.skill_level is None else SkillLevel(model.skill_level),
        equipment=model.equipment,
        cost=_cost(model),
        review_reasons=None
        if model.review_reasons is None
        else tuple(ReviewReason(value) for value in model.review_reasons),
        always_review=model.always_review,
        review_requested_at=model.review_requested_at,
        review_target_due_at=model.review_target_due_at,
        review_due_at=model.review_due_at,
        post_review_flagged=model.post_review_flagged,
        return_reason=model.return_reason,
        hidden_reason=model.hidden_reason,
        removed_at=model.removed_at,
        first_published_at=model.first_published_at,
        review_round=model.review_round,
        unpublished_by_account_status=model.unpublished_by_account_status,
        published_at=model.published_at,
        started_emitted_at=model.started_emitted_at,
        cancellation=_cancellation(model),
        completed_at=model.completed_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
    )


def _insert_values(event: Event) -> dict[str, Any]:
    restriction = event.restriction
    cost = event.cost
    meeting = event.meeting_point
    return {
        "id": event.id,
        "organizer_id": event.organizer_id,
        "client_draft_id": event.client_draft_id,
        "type": event.type.value,
        "state": EventState.DRAFT.value,
        "title": event.title,
        "description": event.description,
        "category_id": event.category_id,
        "languages": [language.value for language in event.languages],
        "city_id": event.city_id,
        "district_id": event.district_id,
        "start_at": event.start_at,
        "end_at": event.end_at,
        "location_place_id": event.location_place_id,
        "location_address": event.location_address,
        "location_point": _wkt(event.location_point),
        "meeting_point_address": None if meeting is None else meeting.address,
        "meeting_point_point": None if meeting is None else _wkt(meeting.point),
        "meeting_point_note": None if meeting is None else meeting.note,
        "capacity": event.capacity,
        "join_policy": event.join_policy.value,
        "join_policy_adjusted": event.join_policy_adjusted,
        "restriction_age_min": None if restriction is None else restriction.age_min,
        "restriction_age_max": None if restriction is None else restriction.age_max,
        "restriction_gender": None
        if restriction is None or restriction.gender is None
        else restriction.gender.value,
        "restriction_justification": None
        if restriction is None or restriction.justification is None
        else restriction.justification.value,
        "skill_level": None if event.skill_level is None else event.skill_level.value,
        "equipment": event.equipment,
        "cost_amount_kzt": None if cost is None else cost.amount_kzt,
        "cost_covers": None if cost is None else cost.covers,
        "cost_how_paid": None if cost is None else cost.how_paid,
        "created_at": event.created_at,
        "updated_at": event.updated_at,
    }


# Written once at insert and never by an edit.
_IMMUTABLE_COLUMNS = frozenset(
    {"id", "organizer_id", "client_draft_id", "type", "state", "created_at"}
)


class SqlAlchemyEventLifecycleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_event(self, event: Event) -> bool:
        statement = (
            postgresql_insert(EventModel)
            .values(**_insert_values(event))
            .on_conflict_do_nothing(index_elements=["organizer_id", "client_draft_id"])
            .returning(EventModel.id)
        )
        inserted = (await self._session.execute(statement)).scalar_one_or_none()
        return inserted is not None

    async def get_event(
        self, event_id: UUID, *, for_update: bool = False, skip_locked: bool = False
    ) -> Event | None:
        statement = (
            _event_select()
            .where(EventModel.id == event_id, EventModel.deleted_at.is_(None))
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update(of=EventModel, skip_locked=skip_locked)
        row = (await self._session.execute(statement)).one_or_none()
        return None if row is None else _to_event(row)

    async def get_event_by_client_draft_id(
        self, organizer_id: UUID, client_draft_id: UUID
    ) -> Event | None:
        statement = (
            _event_select()
            .where(
                EventModel.organizer_id == organizer_id,
                EventModel.client_draft_id == client_draft_id,
                EventModel.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
        row = (await self._session.execute(statement)).one_or_none()
        return None if row is None else _to_event(row)

    async def insert_photos(self, photos: Sequence[EventPhoto]) -> None:
        self._session.add_all(
            EventPhotoModel(
                id=photo.id,
                event_id=photo.event_id,
                media_id=photo.media_id,
                alt_text=photo.alt_text,
                position=photo.position,
            )
            for photo in photos
        )
        await self._session.flush()

    async def list_photos(self, event_id: UUID) -> Sequence[EventPhoto]:
        rows = await self._session.execute(
            select(EventPhotoModel)
            .where(EventPhotoModel.event_id == event_id)
            .order_by(EventPhotoModel.position)
        )
        return [
            EventPhoto(
                id=model.id,
                event_id=model.event_id,
                media_id=model.media_id,
                alt_text=model.alt_text,
                position=model.position,
            )
            for model in rows.scalars()
        ]

    async def write_state(
        self, event_id: UUID, state: EventState, columns: StateColumns, updated_at: datetime
    ) -> None:
        unknown = set(columns) - STATE_COLUMN_NAMES
        if unknown:
            raise ValueError(f"not a state column: {sorted(unknown)}")
        await self._session.execute(
            update(EventModel)
            .where(EventModel.id == event_id)
            .values(state=state.value, updated_at=updated_at, **columns)
        )

    async def list_overdue_reviews(self, now: datetime, limit: int) -> Sequence[tuple[UUID, int]]:
        rows = await self._session.execute(
            select(EventModel.id, EventModel.review_round)
            .where(
                EventModel.state == EventState.UNDER_REVIEW.value,
                EventModel.always_review.is_(False),
                EventModel.review_due_at <= now,
                EventModel.start_at > now,
                EventModel.deleted_at.is_(None),
            )
            .order_by(EventModel.review_due_at, EventModel.id)
            .limit(limit)
        )
        return [(row[0], row[1]) for row in rows.all()]

    async def find_photo_by_media_id(self, media_id: UUID) -> EventPhoto | None:
        model = (
            await self._session.execute(
                select(EventPhotoModel).where(EventPhotoModel.media_id == media_id)
            )
        ).scalar_one_or_none()
        if model is None:
            return None
        return EventPhoto(
            id=model.id,
            event_id=model.event_id,
            media_id=model.media_id,
            alt_text=model.alt_text,
            position=model.position,
        )

    async def write_event_content(self, event: Event) -> None:
        values = {
            column: value
            for column, value in _insert_values(event).items()
            if column not in _IMMUTABLE_COLUMNS
        }
        await self._session.execute(
            update(EventModel).where(EventModel.id == event.id).values(**values)
        )

    async def replace_photos(self, event_id: UUID, photos: Sequence[EventPhoto]) -> None:
        await self._session.execute(
            delete(EventPhotoModel).where(EventPhotoModel.event_id == event_id)
        )
        await self.insert_photos(photos)

    async def insert_change(self, change: EventChange) -> None:
        self._session.add(
            EventChangeModel(
                id=change.id,
                event_id=change.event_id,
                changed_fields=list(change.changed_fields),
                old_values=change.old_values,
                changed_at=change.changed_at,
                within_two_hours_of_start=change.within_two_hours_of_start,
                confirmed_count_at_change=change.confirmed_count_at_change,
                left_after_change_count=change.left_after_change_count,
                counted_as_cancellation=change.counted_as_cancellation,
            )
        )
        await self._session.flush()

    async def soft_delete_event(self, event_id: UUID, deleted_at: datetime) -> None:
        await self._session.execute(
            update(EventModel)
            .where(EventModel.id == event_id)
            .values(deleted_at=deleted_at, updated_at=deleted_at)
        )

    async def list_organizer_event_ids(
        self,
        organizer_id: UUID,
        states: Sequence[EventState],
        *,
        account_status_drafts_only: bool = False,
    ) -> Sequence[UUID]:
        query = select(EventModel.id).where(
            EventModel.organizer_id == organizer_id,
            EventModel.state.in_([state.value for state in states]),
            EventModel.deleted_at.is_(None),
        )
        if account_status_drafts_only:
            query = query.where(EventModel.unpublished_by_account_status.is_(True))
        rows = await self._session.execute(query.order_by(EventModel.start_at, EventModel.id))
        return list(rows.scalars().all())

    async def get_latest_change(
        self, event_id: UUID, at_or_before: datetime, *, for_update: bool = False
    ) -> EventChange | None:
        query = (
            select(EventChangeModel)
            .where(
                EventChangeModel.event_id == event_id,
                EventChangeModel.changed_at <= at_or_before,
            )
            .order_by(EventChangeModel.changed_at.desc(), EventChangeModel.id.desc())
            .limit(1)
        )
        if for_update:
            query = query.with_for_update()
        model = (await self._session.execute(query)).scalar_one_or_none()
        if model is None:
            return None
        return EventChange(
            id=model.id,
            event_id=model.event_id,
            changed_fields=tuple(model.changed_fields),
            old_values=dict(model.old_values),
            changed_at=model.changed_at,
            within_two_hours_of_start=model.within_two_hours_of_start,
            confirmed_count_at_change=model.confirmed_count_at_change,
            left_after_change_count=model.left_after_change_count,
            counted_as_cancellation=model.counted_as_cancellation,
        )

    async def list_start_due(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(EventModel.id)
            .where(
                EventModel.state == EventState.PUBLISHED.value,
                EventModel.started_emitted_at.is_(None),
                EventModel.start_at <= now,
                EventModel.deleted_at.is_(None),
            )
            .order_by(EventModel.start_at, EventModel.id)
            .limit(limit)
        )
        return list(rows.scalars().all())

    async def list_completion_due(self, ended_before: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(EventModel.id)
            .where(
                EventModel.state == EventState.PUBLISHED.value,
                EventModel.end_at <= ended_before,
                EventModel.deleted_at.is_(None),
            )
            .order_by(EventModel.end_at, EventModel.id)
            .limit(limit)
        )
        return list(rows.scalars().all())

    async def delete_photo(self, photo_id: UUID) -> None:
        await self._session.execute(delete(EventPhotoModel).where(EventPhotoModel.id == photo_id))

    async def list_upcoming_ids_at_place(
        self, place_id: UUID, states: Sequence[EventState], now: datetime
    ) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(EventModel.id)
            .where(
                EventModel.location_place_id == place_id,
                EventModel.state.in_([state.value for state in states]),
                EventModel.start_at > now,
                EventModel.deleted_at.is_(None),
            )
            .order_by(EventModel.start_at, EventModel.id)
        )
        return list(rows.scalars().all())

    async def mark_started(self, event_id: UUID, started_at: datetime) -> None:
        await self._session.execute(
            update(EventModel)
            .where(EventModel.id == event_id)
            .values(started_emitted_at=started_at)
        )

    async def write_change_leave_count(
        self, change_id: UUID, left_after_change_count: int, counted_as_cancellation: bool
    ) -> None:
        await self._session.execute(
            update(EventChangeModel)
            .where(EventChangeModel.id == change_id)
            .values(
                left_after_change_count=left_after_change_count,
                counted_as_cancellation=counted_as_cancellation,
            )
        )

    async def insert_transition(self, transition: EventStateTransition) -> None:
        self._session.add(
            EventStateTransitionModel(
                id=transition.id,
                event_id=transition.event_id,
                from_state=None if transition.from_state is None else transition.from_state.value,
                to_state=transition.to_state.value,
                actor_kind=transition.actor_kind.value,
                actor_id=transition.actor_id,
                case_id=transition.case_id,
                reason=transition.reason,
                created_at=transition.created_at,
            )
        )
        await self._session.flush()
