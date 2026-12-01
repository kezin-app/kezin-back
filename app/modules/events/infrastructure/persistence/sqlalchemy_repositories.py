from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from geoalchemy2 import Geometry
from sqlalchemy import Select, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.domain.entities import (
    EventChange,
    EventMembershipFacts,
    EventPhoto,
    EventReadRecord,
    EventRestriction,
    ExportedEvent,
    OrganizerStatsRecord,
)
from app.modules.events.domain.enums import (
    CancelReasonCode,
    EventState,
    EventType,
    JoinPolicy,
    RestrictionGender,
    RestrictionJustification,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventChangeModel,
    EventModel,
    EventPhotoModel,
    EventSaveModel,
)

_POINT = Geometry(geometry_type="POINT", srid=4326)
_FORCE_MAJEURE = CancelReasonCode.WEATHER_OR_FORCE_MAJEURE.value


class SqlAlchemyEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_membership_facts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventMembershipFacts]:
        if not event_ids:
            return {}
        rows = await self._session.execute(
            select(
                EventModel.id,
                EventModel.organizer_id,
                EventModel.state,
                EventModel.start_at,
                EventModel.capacity,
                EventModel.join_policy,
            ).where(EventModel.id.in_(set(event_ids)), EventModel.deleted_at.is_(None))
        )
        return {
            row.id: EventMembershipFacts(
                event_id=row.id,
                organizer_id=row.organizer_id,
                state=EventState(row.state),
                start_at=row.start_at,
                capacity=row.capacity,
                join_policy=JoinPolicy(row.join_policy),
            )
            for row in rows
        }

    async def get_read_records(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventReadRecord]:
        if not event_ids:
            return {}
        last_change = (
            select(func.max(EventChangeModel.changed_at))
            .where(EventChangeModel.event_id == EventModel.id)
            .scalar_subquery()
        )
        point = cast(EventModel.location_point, _POINT)
        rows = await self._session.execute(
            select(
                EventModel,
                func.ST_Y(point).label("lat"),
                func.ST_X(point).label("lng"),
                last_change.label("last_material_change_at"),
            ).where(EventModel.id.in_(set(event_ids)), EventModel.deleted_at.is_(None))
        )
        return {
            row.EventModel.id: _read_record(
                row.EventModel, row.lat, row.lng, row.last_material_change_at
            )
            for row in rows
        }

    async def list_photos(self, event_ids: Sequence[UUID]) -> Mapping[UUID, Sequence[EventPhoto]]:
        if not event_ids:
            return {}
        rows = await self._session.scalars(
            select(EventPhotoModel)
            .where(EventPhotoModel.event_id.in_(set(event_ids)))
            .order_by(EventPhotoModel.event_id, EventPhotoModel.position)
        )
        photos: dict[UUID, list[EventPhoto]] = {}
        for row in rows:
            photos.setdefault(row.event_id, []).append(_photo(row))
        return photos

    async def list_upcoming_ids_by_organizer(
        self, organizer_id: UUID, now: datetime
    ) -> Sequence[UUID]:
        rows = await self._session.scalars(
            select(EventModel.id)
            .where(
                EventModel.organizer_id == organizer_id,
                EventModel.deleted_at.is_(None),
                EventModel.start_at > now,
                or_(
                    EventModel.state.in_(
                        (
                            EventState.UNDER_REVIEW.value,
                            EventState.PUBLISHED.value,
                            EventState.HIDDEN.value,
                        )
                    ),
                    and_(
                        EventModel.state == EventState.DRAFT.value,
                        EventModel.first_published_at.is_not(None),
                    ),
                ),
            )
            .order_by(EventModel.start_at, EventModel.id)
        )
        return list(rows)

    async def list_recommended_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        if not category_ids or limit < 1:
            return []
        rows = await self._session.scalars(
            _published_public()
            .where(
                EventModel.city_id == city_id,
                EventModel.category_id.in_(set(category_ids)),
                EventModel.start_at > starting_after,
            )
            .order_by(EventModel.start_at, EventModel.id)
            .limit(limit)
        )
        return list(rows)

    async def get_organizer_stats(
        self, organizer_ids: Sequence[UUID], since: datetime
    ) -> Mapping[UUID, OrganizerStatsRecord]:
        if not organizer_ids:
            return {}
        counted_cancel = and_(
            EventModel.state == EventState.CANCELLED.value,
            EventModel.cancelled_at >= since,
            EventModel.cancellation_counted.is_(True),
        )
        rows = await self._session.execute(
            select(
                EventModel.organizer_id,
                func.count().filter(EventModel.first_published_at.is_not(None)).label("created"),
                func.count().filter(EventModel.state == EventState.COMPLETED.value).label("held"),
                func.count()
                .filter(and_(counted_cancel, EventModel.cancel_reason_code != _FORCE_MAJEURE))
                .label("cancelled"),
                func.count()
                .filter(and_(counted_cancel, EventModel.cancel_reason_code == _FORCE_MAJEURE))
                .label("force_majeure"),
            )
            .where(EventModel.organizer_id.in_(set(organizer_ids)), EventModel.deleted_at.is_(None))
            .group_by(EventModel.organizer_id)
        )
        stats = {
            row.organizer_id: {
                "events_created": row.created,
                "events_held": row.held,
                "counted_cancellations": row.cancelled,
                "force_majeure_cancellations": row.force_majeure,
                "counted_changes": 0,
            }
            for row in rows
        }
        changes = await self._session.execute(
            select(EventModel.organizer_id, func.count())
            .select_from(EventChangeModel)
            .join(EventModel, EventModel.id == EventChangeModel.event_id)
            .where(
                EventModel.organizer_id.in_(set(organizer_ids)),
                EventChangeModel.counted_as_cancellation.is_(True),
                EventChangeModel.changed_at >= since,
            )
            .group_by(EventModel.organizer_id)
        )
        for organizer_id, count in changes:
            stats.setdefault(
                organizer_id,
                {
                    "events_created": 0,
                    "events_held": 0,
                    "counted_cancellations": 0,
                    "force_majeure_cancellations": 0,
                    "counted_changes": 0,
                },
            )["counted_changes"] = count
        return {
            organizer_id: OrganizerStatsRecord(organizer_id=organizer_id, **values)
            for organizer_id, values in stats.items()
        }

    async def count_upcoming_public_by_place(
        self, place_ids: Sequence[UUID], now: datetime
    ) -> Mapping[UUID, int]:
        if not place_ids:
            return {}
        rows = await self._session.execute(
            select(EventModel.location_place_id, func.count())
            .where(
                EventModel.id.in_(
                    _published_public().where(
                        EventModel.location_place_id.in_(set(place_ids)),
                        EventModel.start_at > now,
                    )
                )
            )
            .group_by(EventModel.location_place_id)
        )
        return {place_id: count for place_id, count in rows if place_id is not None}

    async def count_upcoming_public_by_category(
        self, city_id: UUID, now: datetime
    ) -> Mapping[UUID, int]:
        rows = await self._session.execute(
            select(EventModel.category_id, func.count())
            .where(
                EventModel.id.in_(
                    _published_public().where(
                        EventModel.city_id == city_id, EventModel.start_at > now
                    )
                )
            )
            .group_by(EventModel.category_id)
        )
        return {category_id: count for category_id, count in rows}

    async def list_for_export(self, user_id: UUID) -> Sequence[ExportedEvent]:
        events = list(
            await self._session.scalars(
                select(EventModel)
                .where(EventModel.organizer_id == user_id, EventModel.deleted_at.is_(None))
                .order_by(EventModel.created_at, EventModel.id)
            )
        )
        event_ids = [event.id for event in events]
        photos = await self.list_photos(event_ids)
        changes: dict[UUID, list[EventChange]] = {}
        if event_ids:
            for change in await self._session.scalars(
                select(EventChangeModel)
                .where(EventChangeModel.event_id.in_(event_ids))
                .order_by(EventChangeModel.changed_at, EventChangeModel.id)
            ):
                changes.setdefault(change.event_id, []).append(_change(change))
        return [
            _exported(event, photos.get(event.id, ()), changes.get(event.id, ()))
            for event in events
        ]

    async def list_saved_for_export(self, user_id: UUID) -> Sequence[tuple[UUID, datetime]]:
        rows = await self._session.execute(
            select(EventSaveModel.event_id, EventSaveModel.created_at)
            .join(EventModel, EventModel.id == EventSaveModel.event_id)
            .where(EventSaveModel.user_id == user_id, EventModel.deleted_at.is_(None))
            .order_by(EventSaveModel.created_at.desc(), EventSaveModel.event_id)
        )
        return [(event_id, saved_at) for event_id, saved_at in rows]


def _published_public() -> Select[Any]:
    return select(EventModel.id).where(
        EventModel.state == EventState.PUBLISHED.value,
        EventModel.type == EventType.PUBLIC.value,
        EventModel.deleted_at.is_(None),
    )


def _restriction(row: EventModel) -> EventRestriction | None:
    if (
        row.restriction_age_min is None
        and row.restriction_age_max is None
        and row.restriction_gender is None
    ):
        return None
    return EventRestriction(
        age_min=row.restriction_age_min,
        age_max=row.restriction_age_max,
        gender=RestrictionGender(row.restriction_gender) if row.restriction_gender else None,
        justification=(
            RestrictionJustification(row.restriction_justification)
            if row.restriction_justification
            else None
        ),
    )


def _read_record(
    row: EventModel, lat: float, lng: float, last_material_change_at: datetime | None
) -> EventReadRecord:
    return EventReadRecord(
        id=row.id,
        organizer_id=row.organizer_id,
        type=EventType(row.type),
        state=EventState(row.state),
        title=row.title,
        category_id=row.category_id,
        city_id=row.city_id,
        start_at=row.start_at,
        end_at=row.end_at,
        capacity=row.capacity,
        join_policy=JoinPolicy(row.join_policy),
        restriction=_restriction(row),
        place_id=row.location_place_id,
        location_address=row.location_address,
        location_lat=float(lat),
        location_lng=float(lng),
        meeting_point_address=row.meeting_point_address,
        cancelled_at=row.cancelled_at,
        cancel_reason_code=(
            CancelReasonCode(row.cancel_reason_code) if row.cancel_reason_code else None
        ),
        cancel_reason_text=row.cancel_reason_text,
        first_published_at=row.first_published_at,
        last_material_change_at=last_material_change_at,
        review_round=row.review_round,
    )


def _photo(row: EventPhotoModel) -> EventPhoto:
    return EventPhoto(
        id=row.id,
        event_id=row.event_id,
        media_id=row.media_id,
        alt_text=row.alt_text,
        position=row.position,
    )


def _change(row: EventChangeModel) -> EventChange:
    return EventChange(
        id=row.id,
        event_id=row.event_id,
        changed_fields=tuple(row.changed_fields),
        old_values=dict(row.old_values),
        changed_at=row.changed_at,
        within_two_hours_of_start=row.within_two_hours_of_start,
        confirmed_count_at_change=row.confirmed_count_at_change,
        left_after_change_count=row.left_after_change_count,
        counted_as_cancellation=row.counted_as_cancellation,
    )


def _exported(
    row: EventModel, photos: Sequence[EventPhoto], changes: Sequence[EventChange]
) -> ExportedEvent:
    return ExportedEvent(
        id=row.id,
        type=EventType(row.type),
        state=EventState(row.state),
        title=row.title,
        description=row.description,
        category_id=row.category_id,
        languages=tuple(row.languages),
        city_id=row.city_id,
        start_at=row.start_at,
        end_at=row.end_at,
        location_address=row.location_address,
        capacity=row.capacity,
        join_policy=JoinPolicy(row.join_policy),
        created_at=row.created_at,
        first_published_at=row.first_published_at,
        cancelled_at=row.cancelled_at,
        cancel_reason_code=(
            CancelReasonCode(row.cancel_reason_code) if row.cancel_reason_code else None
        ),
        cancel_reason_text=row.cancel_reason_text,
        completed_at=row.completed_at,
        photo_alt_texts=tuple(photo.alt_text for photo in photos),
        changes=tuple(changes),
    )
