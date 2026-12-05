from dataclasses import dataclass
from uuid import UUID

from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.modules.events.application.dto import EventLocationChoice
from app.modules.events.domain.entities import GeoPoint
from app.modules.events.domain.exceptions import (
    EventCategoryInvalidError,
    EventCityInvalidError,
    EventLocationInvalidError,
    EventPlaceNotFoundError,
)
from app.modules.events.domain.rules.event_validation import validate_location_choice


@dataclass(frozen=True)
class ResolvedLocation:
    address: str
    point: GeoPoint
    place_id: UUID | None
    district_id: UUID | None


async def resolve_event_location(
    *,
    category_id: UUID,
    city_id: UUID,
    location: EventLocationChoice,
    language: str,
    catalogs: CatalogReader,
    places: PlaceCatalogReader,
) -> ResolvedLocation:
    """Checks the category, the city and the location against their owners and derives the
    address, the map point and the district (BRQ-04 S7.4, S7.5; Decision Q-DISTRICT).

    A catalog place gives its own address and point; a typed address keeps the client's point.
    The district comes from the city polygons, else from the place.
    """
    categories = await catalogs.get_categories([category_id], language)
    category = categories.get(category_id)
    if category is None or not category.is_active:
        raise EventCategoryInvalidError
    cities = await catalogs.get_cities([city_id], language)
    city = cities.get(city_id)
    if city is None or not city.is_active:
        raise EventCityInvalidError
    validate_location_choice(
        has_place=location.place_id is not None, has_address=location.address is not None
    )
    place_district: UUID | None = None
    if location.place_id is not None:
        found = (await places.get_places([location.place_id], language)).get(location.place_id)
        if found is None or found.is_archived or found.city_id != city_id:
            raise EventPlaceNotFoundError
        address, point, place_district = (
            found.address,
            GeoPoint(latitude=found.lat, longitude=found.lng),
            found.district_id,
        )
    else:
        if location.address is None or location.point is None:
            raise EventLocationInvalidError
        address, point = location.address, location.point
    district_id = await catalogs.resolve_district(city_id, point.latitude, point.longitude)
    return ResolvedLocation(
        address=address,
        point=point,
        place_id=location.place_id,
        district_id=district_id or place_district,
    )
