from datetime import date
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.common.localization.service import get_locale
from app.modules.places.application.dto import AdminPlaceDto, AdminStaffRefDto
from app.modules.places.application.mappers.admin_place_mapper import admin_photos, admin_place
from app.modules.places.domain.exceptions import PlaceNotFoundError
from app.modules.places.domain.interfaces.repositories import (
    AdminPlaceRepository,
    PlaceRepository,
)

_EMPTY_CITY = CatalogItemValue(id=UUID(int=0), name="", slug="", is_active=False)


async def load_admin_place(
    places: PlaceRepository,
    admin_places: AdminPlaceRepository,
    catalogs: CatalogReader,
    activity: EventActivityReader,
    media: MediaReader,
    people: PersonReader,
    place_id: UUID,
    today: date,
) -> AdminPlaceDto:
    """The full staff view of one place of any state. Raises `PlaceNotFoundError`."""
    language = get_locale()
    record = (await places.get_places([place_id])).get(place_id)
    stamps = await admin_places.get_stamps(place_id)
    if record is None or stamps is None:
        raise PlaceNotFoundError()
    photos = await places.list_photos(place_id)
    exceptions = await places.list_all_exceptions(place_id)
    category_ids = await places.list_category_ids(place_id)
    city = (await catalogs.get_cities([record.city_id], language)).get(record.city_id)
    district = (
        (await catalogs.get_districts([record.district_id], language)).get(record.district_id)
        if record.district_id
        else None
    )
    categories = await catalogs.get_categories(category_ids, language)
    counts = await activity.count_upcoming_public_events_by_place([place_id])
    images = await media.get_images([photo.media_id for photo in photos])
    staff_ids = {item for item in (stamps.created_by, stamps.updated_by) if item is not None}
    refs = await people.get_person_refs(staff_ids) if staff_ids else {}
    return admin_place(
        record,
        stamps,
        city=city or _EMPTY_CITY,
        district=district,
        exceptions=exceptions,
        photos=admin_photos(photos, images),
        categories=tuple(categories[item] for item in category_ids if item in categories),
        staff={
            user_id: AdminStaffRefDto(user_id, ref.display_name[:40])
            for user_id, ref in refs.items()
        },
        upcoming_events_count=counts.get(place_id, 0),
        today=today,
    )
