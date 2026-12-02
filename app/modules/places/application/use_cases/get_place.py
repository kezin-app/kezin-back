from collections.abc import Mapping
from datetime import date
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaReader
from app.common.localization.service import get_locale
from app.modules.places.application.dto import GetPlaceQuery, PlaceDetailDto
from app.modules.places.application.mappers.place_card_mapper import (
    cover_image,
    place_card,
)
from app.modules.places.application.mappers.place_detail_mapper import (
    hours_exceptions_dto,
    photo_images,
    weekly_hours_dto,
)
from app.modules.places.domain.entities import HoursException
from app.modules.places.domain.exceptions import PlaceNotFoundError, PlaceQueryInvalidError
from app.modules.places.domain.interfaces.repositories import PlaceRepository
from app.modules.places.domain.rules.localized_text import localized_text

_EMPTY_CITY = CatalogItemValue(id=UUID(int=0), name="", slug="", is_active=False)


class GetPlaceUseCase:
    """`places_get_place` (places.yaml; BRQ-04 S7.3, S7.4, S7.6, R14, A20, AC16, AC18; BRQ-03 A12).

    Guest-callable. A place of any state is returned, so an event page keeps its place card after
    the place is archived (A20). A request without a user token gets the same fields with
    `how_to_get` and `tips` null (decision G1). `on_date` fills `hours_on_date`; `start_at` with
    `end_at` fills `availability`.

    Read order: place, cover and photos, exceptions, categories, catalog names, event count,
    images. Nothing is written and the clock is not read.
    """

    def __init__(
        self,
        places: PlaceRepository,
        catalogs: CatalogReader,
        activity: EventActivityReader,
        media: MediaReader,
    ) -> None:
        self._places = places
        self._catalogs = catalogs
        self._activity = activity
        self._media = media

    async def execute(self, query: GetPlaceQuery) -> PlaceDetailDto:
        if (query.start_at is None) != (query.end_at is None):
            raise PlaceQueryInvalidError("end_at" if query.end_at is None else "start_at")
        if query.start_at and query.end_at and query.end_at <= query.start_at:
            raise PlaceQueryInvalidError("end_at")
        language = get_locale()
        record = (await self._places.get_places([query.place_id])).get(query.place_id)
        if record is None:
            raise PlaceNotFoundError()
        photos = await self._places.list_photos(record.id)
        exceptions = await self._places.list_all_exceptions(record.id)
        category_ids = await self._places.list_category_ids(record.id)
        exception_by_date: Mapping[date, HoursException] = {
            exception.on_date: exception for exception in exceptions
        }
        city = (await self._catalogs.get_cities([record.city_id], language)).get(record.city_id)
        district = (
            (await self._catalogs.get_districts([record.district_id], language)).get(
                record.district_id
            )
            if record.district_id
            else None
        )
        categories = await self._catalogs.get_categories(category_ids, language)
        counts = await self._activity.count_upcoming_public_events_by_place([record.id])
        images = await self._media.get_images([photo.media_id for photo in photos])
        cover = next((photo for photo in photos if photo.position == 0), None)
        card = place_card(
            record,
            language=language,
            cover=cover_image(cover, images, language),
            city=city or _EMPTY_CITY,
            district=district,
            upcoming_events_count=counts.get(record.id, 0),
            on_date=query.on_date,
            start_at=query.start_at,
            end_at=query.end_at,
            exceptions=exception_by_date,
        )
        return PlaceDetailDto(
            card=card,
            photos=photo_images(photos, images, language),
            description=localized_text(record.description, language),
            weekly_hours=weekly_hours_dto(record),
            hours_exceptions=hours_exceptions_dto(exceptions, language),
            how_to_get=localized_text(record.how_to_get, language) if query.is_signed_in else None,
            tips=localized_text(record.tips, language) if query.is_signed_in else None,
            categories=tuple(
                categories[category_id] for category_id in category_ids if category_id in categories
            ),
            state=record.state,
        )
