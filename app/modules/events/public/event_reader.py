"""`EventReader` over the events tables (`_ports.md`; BRQ-02 S5.1; BRQ-13 S3).

Every method only reads. The cover is the visible photo with the lowest position: a hidden or
removed image is simply absent from `MediaReader`, so the next one in order takes over. The exact
address of a Private Event goes only to its organizer and to going members (BRQ-05 R12,
BRQ-08 R5). A database failure fails closed with `DEPENDENCY_UNAVAILABLE`.
"""

import dataclasses
from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import (
    EventFacts,
    EventRefValue,
    EventRestrictionFacts,
    EventViewerSummary,
)
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.exceptions.base import DependencyUnavailableError
from app.common.localization.service import DEFAULT_LOCALE, reset_locale, set_locale, translate
from app.modules.events.domain.entities import EventPhoto, EventReadRecord
from app.modules.events.domain.enums import CancelReasonCode, EventType
from app.modules.events.domain.interfaces.repositories import EventRepository

_DEPENDENCY = "database"


class EventsEventReader:
    def __init__(
        self,
        events: EventRepository,
        memberships: EventMembershipReader,
        media: MediaReader,
        places: PlaceCatalogReader,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._memberships = memberships
        self._media = media
        self._places = places
        self._clock = clock

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return (await self.get_events([event_id])).get(event_id)

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        records = await self._records(event_ids)
        if not records:
            return {}
        covers = await self._covers(records)
        places = await self._places.get_places(
            sorted({record.place_id for record in records.values() if record.place_id}, key=str),
            DEFAULT_LOCALE,
        )
        return {
            event_id: _facts(
                record,
                cover_media_id=covers[event_id].media_id if event_id in covers else None,
                place_name=(
                    places[record.place_id].name
                    if record.place_id is not None and record.place_id in places
                    else None
                ),
            )
            for event_id, record in records.items()
        }

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        try:
            return await self._events.list_upcoming_ids_by_organizer(organizer_id, self._clock())
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        records = await self._records(event_ids)
        if not records:
            return {}
        covers = await self._covers(records)
        private_to_check = [
            event_id
            for event_id, record in records.items()
            if record.type is EventType.PRIVATE and record.organizer_id != viewer_id
        ]
        relations = (
            await self._memberships.get_user_relations(viewer_id, private_to_check)
            if private_to_check
            else {}
        )
        summaries: dict[UUID, EventViewerSummary] = {}
        for event_id, record in records.items():
            relation = relations.get(event_id)
            may_see_address = (
                record.type is EventType.PUBLIC
                or record.organizer_id == viewer_id
                or (relation is not None and relation.relation is ViewerRelation.GOING)
            )
            summaries[event_id] = EventViewerSummary(
                ref=EventRefValue(
                    event_id=event_id,
                    title=record.title,
                    type=record.type.value,
                    state=record.state.value,
                    start_at=record.start_at,
                    end_at=record.end_at,
                ),
                cover=covers.get(event_id),
                place_text=record.location_address if may_see_address else None,
                cancellation_reason=_cancellation_reason(record, language),
            )
        return summaries

    async def list_recommended_event_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        try:
            return await self._events.list_recommended_ids(
                city_id, category_ids, starting_after, limit
            )
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def _records(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventReadRecord]:
        try:
            return await self._events.get_read_records(list(dict.fromkeys(event_ids)))
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def _covers(
        self, records: Mapping[UUID, EventReadRecord]
    ) -> Mapping[UUID, MediaImageValue]:
        try:
            photos = await self._events.list_photos_for_events(list(records))
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        media_ids = {photo.media_id for event_photos in photos.values() for photo in event_photos}
        if not media_ids:
            return {}
        images = await self._media.get_images(media_ids)
        covers: dict[UUID, MediaImageValue] = {}
        for event_id, event_photos in photos.items():
            for photo in event_photos:
                image = images.get(photo.media_id)
                if image is not None:
                    covers[event_id] = _cover(photo, image)
                    break
        return covers


def _cover(photo: EventPhoto, image: MediaImageValue) -> MediaImageValue:
    return dataclasses.replace(image, alt_text=photo.alt_text)


def _cancellation_reason(record: EventReadRecord, language: str) -> str | None:
    code = record.cancel_reason_code
    if code is None:
        return None
    if code is CancelReasonCode.OTHER:
        return record.cancel_reason_text
    token = set_locale(language)
    try:
        return translate(f"event_cancel_reason_{code.value}")
    finally:
        reset_locale(token)


def _facts(
    record: EventReadRecord, *, cover_media_id: UUID | None, place_name: str | None
) -> EventFacts:
    restriction = record.restriction
    return EventFacts(
        event_id=record.id,
        organizer_id=record.organizer_id,
        type=record.type.value,
        state=record.state.value,
        title=record.title,
        category_id=record.category_id,
        city_id=record.city_id,
        start_at=record.start_at,
        end_at=record.end_at,
        capacity=record.capacity,
        join_policy=record.join_policy.value,
        restriction=(
            EventRestrictionFacts(
                age_min=restriction.age_min,
                age_max=restriction.age_max,
                gender=restriction.gender.value if restriction.gender else None,
                justification=(
                    restriction.justification.value if restriction.justification else ""
                ),
            )
            if restriction is not None
            else None
        ),
        place_id=record.place_id,
        place_name=place_name,
        location_text=record.location_address,
        location_lat=record.location_lat,
        location_lng=record.location_lng,
        meeting_point_text=record.meeting_point_address,
        cover_media_id=cover_media_id,
        cancelled_at=record.cancelled_at,
        first_published_at=record.first_published_at,
        last_material_change_at=record.last_material_change_at,
        review_round=record.review_round,
    )
