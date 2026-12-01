from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.domain.entities import (
    Event,
    EventCancellation,
    EventCost,
    EventMembershipFacts,
    EventPhoto,
    EventRestriction,
    GeoPoint,
    MeetingPoint,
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
    EventModel,
    EventPhotoModel,
    EventSaveModel,
)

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
                select(EventModel, _LOCATION_LAT, _LOCATION_LNG, _MEETING_LAT, _MEETING_LNG).where(
                    EventModel.id == event_id, EventModel.deleted_at.is_(None)
                )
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
