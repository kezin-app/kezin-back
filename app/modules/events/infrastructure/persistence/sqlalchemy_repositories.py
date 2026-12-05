from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from geoalchemy2 import Geography, Geometry
from sqlalchemy import (
    ARRAY,
    Date,
    String,
    and_,
    bindparam,
    case,
    cast,
    delete,
    func,
    literal_column,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement, Select

from app.modules.events.domain.entities import (
    AdminEventSearch,
    Event,
    EventCancellation,
    EventChange,
    EventCost,
    EventMembershipFacts,
    EventPhoto,
    EventReadRecord,
    EventRestriction,
    EventStateTransition,
    ExportedEvent,
    FeedCriteria,
    GeoPoint,
    MeetingPoint,
    OrganizerStatsRecord,
    SavedEventRef,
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
    SavedSortKey,
    SkillLevel,
)
from app.modules.events.domain.rules.time_groups import end_of_week
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventChangeModel,
    EventModel,
    EventPhotoModel,
    EventSaveModel,
    EventStateTransitionModel,
)

_POINT = Geometry(geometry_type="POINT", srid=4326)
_FORCE_MAJEURE = "weather_or_force_majeure"
_LOCATION_LAT = func.ST_Y(literal_column("events.location_point::geometry")).label("location_lat")
_LOCATION_LNG = func.ST_X(literal_column("events.location_point::geometry")).label("location_lng")
_MEETING_LAT = func.ST_Y(literal_column("events.meeting_point_point::geometry")).label(
    "meeting_lat"
)
_MEETING_LNG = func.ST_X(literal_column("events.meeting_point_point::geometry")).label(
    "meeting_lng"
)


def to_event(
    model: EventModel,
    *,
    location_lat: float,
    location_lng: float,
    meeting_lat: float | None,
    meeting_lng: float | None,
) -> Event:
    meeting_point = None
    if (
        model.meeting_point_address is not None
        and meeting_lat is not None
        and meeting_lng is not None
    ):
        meeting_point = MeetingPoint(
            address=model.meeting_point_address,
            point=GeoPoint(latitude=meeting_lat, longitude=meeting_lng),
            note=model.meeting_point_note,
        )
    restriction = None
    if (
        model.restriction_age_min is not None
        or model.restriction_age_max is not None
        or model.restriction_gender is not None
    ):
        restriction = EventRestriction(
            age_min=model.restriction_age_min,
            age_max=model.restriction_age_max,
            gender=(
                RestrictionGender(model.restriction_gender) if model.restriction_gender else None
            ),
            justification=(
                RestrictionJustification(model.restriction_justification)
                if model.restriction_justification
                else None
            ),
        )
    cost = None
    if model.cost_amount_kzt is not None and model.cost_covers is not None:
        cost = EventCost(
            amount_kzt=model.cost_amount_kzt,
            covers=model.cost_covers,
            how_paid=model.cost_how_paid,
        )
    cancellation = None
    if model.cancelled_at is not None and model.cancel_reason_code is not None:
        cancellation = EventCancellation(
            cancelled_at=model.cancelled_at,
            reason_code=CancelReasonCode(model.cancel_reason_code),
            reason_text=model.cancel_reason_text,
            cancelled_by=ActorKind(model.cancelled_by or ActorKind.SYSTEM.value),
            counted=model.cancellation_counted,
        )
    return Event(
        id=model.id,
        organizer_id=model.organizer_id,
        client_draft_id=model.client_draft_id,
        type=EventType(model.type),
        state=EventState(model.state),
        title=model.title,
        description=model.description,
        category_id=model.category_id,
        languages=tuple(EventLanguage(language) for language in model.languages),
        city_id=model.city_id,
        district_id=model.district_id,
        start_at=model.start_at,
        end_at=model.end_at,
        location_place_id=model.location_place_id,
        location_address=model.location_address,
        location_point=GeoPoint(latitude=location_lat, longitude=location_lng),
        meeting_point=meeting_point,
        capacity=model.capacity,
        join_policy=JoinPolicy(model.join_policy),
        join_policy_adjusted=model.join_policy_adjusted,
        restriction=restriction,
        skill_level=SkillLevel(model.skill_level) if model.skill_level else None,
        equipment=model.equipment,
        cost=cost,
        review_reasons=(
            tuple(ReviewReason(reason) for reason in model.review_reasons)
            if model.review_reasons is not None
            else None
        ),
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
        cancellation=cancellation,
        completed_at=model.completed_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
    )


ALMATY_TIME_ZONE = "Asia/Almaty"
SATURDAY_ISODOW = 6
SUNDAY_ISODOW = 7


def _local_day() -> ColumnElement[Any]:
    return cast(func.timezone(ALMATY_TIME_ZONE, EventModel.start_at), Date)


def _time_group_rank(criteria: FeedCriteria) -> ColumnElement[int]:
    """The SQL twin of `domain.rules.time_groups.time_group`, as the rank of the group."""
    today = criteria.now.astimezone(ZoneInfo(ALMATY_TIME_ZONE)).date()
    local_day = _local_day()
    return case(
        (local_day <= today, 0),
        (local_day == today + timedelta(days=1), 1),
        (
            and_(
                func.extract("isodow", local_day).in_((SATURDAY_ISODOW, SUNDAY_ISODOW)),
                local_day <= end_of_week(today),
            ),
            2,
        ),
        else_=3,
    )


def _feed_conditions(criteria: FeedCriteria) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [
        EventModel.state == EventState.PUBLISHED.value,
        EventModel.type == EventType.PUBLIC.value,
        EventModel.deleted_at.is_(None),
        EventModel.city_id == criteria.city_id,
        EventModel.start_at >= criteria.starts_after,
    ]
    if criteria.excluded_organizer_ids:
        conditions.append(EventModel.organizer_id.not_in(criteria.excluded_organizer_ids))
    if criteria.category_ids:
        conditions.append(EventModel.category_id.in_(criteria.category_ids))
    if criteria.languages:
        languages = bindparam(
            "feed_languages",
            [language.value for language in criteria.languages],
            type_=ARRAY(String(8)),
        )
        conditions.append(EventModel.languages.op("&&")(languages))
    if criteria.date_from is not None:
        conditions.append(_local_day() >= criteria.date_from)
    if criteria.date_to is not None:
        conditions.append(_local_day() <= criteria.date_to)
    if criteria.district_id is not None:
        conditions.append(EventModel.district_id == criteria.district_id)
    if criteria.query is not None:
        conditions.append(
            EventModel.search_text.ilike(_contains_pattern(criteria.query), escape="\\")
        )
    return conditions


_ADMIN_SORT_COLUMNS: dict[str, Any] = {
    "start_at": EventModel.start_at,
    "created_at": EventModel.created_at,
    "review_due_at": EventModel.review_due_at,
}


def _contains_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _feed_order(criteria: FeedCriteria) -> list[Any]:
    """Time group, then (personalized) interest match and proximity, then start and id."""
    order: list[Any] = [_time_group_rank(criteria)] if criteria.group_by_time else []
    if criteria.title_match_first and criteria.query is not None:
        order.append(
            case(
                (EventModel.title.ilike(_contains_pattern(criteria.query), escape="\\"), 0), else_=1
            )
        )
    ranking = criteria.ranking
    if ranking is not None:
        if ranking.interest_ids:
            order.append(case((EventModel.category_id.in_(ranking.interest_ids), 0), else_=1))
        if ranking.district_id is not None:
            order.append(case((EventModel.district_id == ranking.district_id, 0), else_=1))
        if ranking.near is not None:
            near = cast(
                func.ST_SetSRID(
                    func.ST_MakePoint(ranking.near.longitude, ranking.near.latitude), 4326
                ),
                Geography(geometry_type="POINT", srid=4326),
            )
            order.append(func.ST_Distance(EventModel.location_point, near))
    order.extend([EventModel.start_at, EventModel.id])
    return order


def _feed_select(criteria: FeedCriteria) -> Select[Any]:
    return select(EventModel.id).where(*_feed_conditions(criteria))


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

    async def get_event(self, event_id: UUID) -> Event | None:
        row = (
            await self._session.execute(
                select(EventModel, _LOCATION_LAT, _LOCATION_LNG, _MEETING_LAT, _MEETING_LNG)
                .where(EventModel.id == event_id, EventModel.deleted_at.is_(None))
                # The write side updates this row by statement in the same transaction.
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        if row is None:
            return None
        model, location_lat, location_lng, meeting_lat, meeting_lng = row
        return to_event(
            model,
            location_lat=location_lat,
            location_lng=location_lng,
            meeting_lat=meeting_lat,
            meeting_lng=meeting_lng,
        )

    async def list_photos(self, event_id: UUID) -> Sequence[EventPhoto]:
        models = await self._session.scalars(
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
            for model in models
        ]

    async def is_saved(self, user_id: UUID, event_id: UUID) -> bool:
        saved = await self._session.scalar(
            select(EventSaveModel.event_id).where(
                EventSaveModel.user_id == user_id, EventSaveModel.event_id == event_id
            )
        )
        return saved is not None

    async def select_feed_event_ids(
        self, criteria: FeedCriteria, *, offset: int = 0, limit: int | None = None
    ) -> Sequence[UUID]:
        statement = _feed_select(criteria).order_by(*_feed_order(criteria))
        if limit is not None:
            statement = statement.offset(offset).limit(limit)
        return list(await self._session.scalars(statement))

    async def count_feed_events(self, criteria: FeedCriteria) -> int:
        statement = select(func.count()).select_from(_feed_select(criteria).subquery())
        return int(await self._session.scalar(statement) or 0)

    async def search_admin_event_ids(self, search: AdminEventSearch) -> tuple[Sequence[UUID], int]:
        conditions: list[ColumnElement[bool]] = [EventModel.deleted_at.is_(None)]
        if search.event_id is not None:
            conditions.append(EventModel.id == search.event_id)
        if search.title_text is not None:
            conditions.append(
                EventModel.title.ilike(_contains_pattern(search.title_text), escape="\\")
            )
        if search.organizer_id is not None:
            conditions.append(EventModel.organizer_id == search.organizer_id)
        if search.states:
            conditions.append(EventModel.state.in_([state.value for state in search.states]))
        if search.type is not None:
            conditions.append(EventModel.type == search.type.value)
        if search.post_review_flagged is not None:
            conditions.append(EventModel.post_review_flagged.is_(search.post_review_flagged))
        if search.start_from is not None:
            conditions.append(EventModel.start_at >= search.start_from)
        if search.start_to is not None:
            conditions.append(EventModel.start_at <= search.start_to)
        column = _ADMIN_SORT_COLUMNS[search.sort_key]
        order = column.desc().nulls_last() if search.descending else column.asc().nulls_last()
        ids = await self._session.scalars(
            select(EventModel.id)
            .where(*conditions)
            .order_by(order, EventModel.id)
            .offset(search.offset)
            .limit(search.limit)
        )
        total = await self._session.scalar(
            select(func.count()).select_from(EventModel).where(*conditions)
        )
        return list(ids), int(total or 0)

    async def list_transitions(self, event_id: UUID) -> Sequence[EventStateTransition]:
        models = await self._session.scalars(
            select(EventStateTransitionModel)
            .where(EventStateTransitionModel.event_id == event_id)
            .order_by(EventStateTransitionModel.created_at, EventStateTransitionModel.id)
        )
        return [
            EventStateTransition(
                id=model.id,
                event_id=model.event_id,
                from_state=None if model.from_state is None else EventState(model.from_state),
                to_state=EventState(model.to_state),
                actor_kind=ActorKind(model.actor_kind),
                actor_id=model.actor_id,
                case_id=model.case_id,
                reason=model.reason,
                created_at=model.created_at,
            )
            for model in models
        ]

    async def list_changes(self, event_id: UUID) -> Sequence[EventChange]:
        models = await self._session.scalars(
            select(EventChangeModel)
            .where(EventChangeModel.event_id == event_id)
            .order_by(EventChangeModel.changed_at, EventChangeModel.id)
        )
        return [
            EventChange(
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
            for model in models
        ]

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, Event]:
        if not event_ids:
            return {}
        rows = await self._session.execute(
            select(EventModel, _LOCATION_LAT, _LOCATION_LNG, _MEETING_LAT, _MEETING_LNG).where(
                EventModel.id.in_(set(event_ids)), EventModel.deleted_at.is_(None)
            )
        )
        return {
            model.id: to_event(
                model,
                location_lat=location_lat,
                location_lng=location_lng,
                meeting_lat=meeting_lat,
                meeting_lng=meeting_lng,
            )
            for model, location_lat, location_lng, meeting_lat, meeting_lng in rows
        }

    async def list_photos_for_events(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, Sequence[EventPhoto]]:
        if not event_ids:
            return {}
        models = await self._session.scalars(
            select(EventPhotoModel)
            .where(EventPhotoModel.event_id.in_(set(event_ids)))
            .order_by(EventPhotoModel.event_id, EventPhotoModel.position)
        )
        photos: dict[UUID, list[EventPhoto]] = {}
        for model in models:
            photos.setdefault(model.event_id, []).append(
                EventPhoto(
                    id=model.id,
                    event_id=model.event_id,
                    media_id=model.media_id,
                    alt_text=model.alt_text,
                    position=model.position,
                )
            )
        return photos

    async def get_saved_event_ids(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> frozenset[UUID]:
        if not event_ids:
            return frozenset()
        saved = await self._session.scalars(
            select(EventSaveModel.event_id).where(
                EventSaveModel.user_id == user_id, EventSaveModel.event_id.in_(set(event_ids))
            )
        )
        return frozenset(saved)

    async def add_save(self, user_id: UUID, event_id: UUID, saved_at: datetime) -> None:
        await self._session.execute(
            postgres_insert(EventSaveModel)
            .values(user_id=user_id, event_id=event_id, created_at=saved_at)
            .on_conflict_do_nothing(index_elements=["user_id", "event_id"])
        )

    async def remove_save(self, user_id: UUID, event_id: UUID) -> None:
        await self._session.execute(
            delete(EventSaveModel).where(
                EventSaveModel.user_id == user_id, EventSaveModel.event_id == event_id
            )
        )

    async def list_saved_event_refs(
        self, user_id: UUID, *, sort_key: SavedSortKey, descending: bool
    ) -> Sequence[SavedEventRef]:
        column = (
            EventSaveModel.created_at
            if sort_key is SavedSortKey.CREATED_AT
            else EventModel.start_at
        )
        direction = column.desc() if descending else column.asc()
        rows = await self._session.execute(
            select(EventModel.id, EventModel.organizer_id, EventModel.type)
            .join(EventSaveModel, EventSaveModel.event_id == EventModel.id)
            .where(
                EventSaveModel.user_id == user_id,
                EventModel.deleted_at.is_(None),
                EventModel.state.in_(
                    (
                        EventState.PUBLISHED.value,
                        EventState.COMPLETED.value,
                        EventState.CANCELLED.value,
                    )
                ),
            )
            .order_by(direction, EventModel.id)
        )
        return [
            SavedEventRef(event_id=row.id, organizer_id=row.organizer_id, type=EventType(row.type))
            for row in rows
        ]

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
        photos = await self.list_photos_for_events(event_ids)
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
