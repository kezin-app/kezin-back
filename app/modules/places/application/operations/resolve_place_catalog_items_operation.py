from dataclasses import replace

from app.common.contracts.catalogs import CatalogReader
from app.common.localization.service import get_locale
from app.modules.places.domain.entities import PlaceDraft
from app.modules.places.domain.exceptions import CatalogItemInvalidError


async def resolve_place_catalog_items(catalogs: CatalogReader, draft: PlaceDraft) -> PlaceDraft:
    """Check the city, district and categories of the draft and fill the district.

    A city, district or category that is unknown or inactive is `CATALOG_ITEM_INVALID`. A draft
    without a district gets the one that contains its point, or none outside every district
    (Decision Q-DISTRICT). The catalog port does not tell which city a district belongs to, so
    only its existence and activity are checked.
    """
    language = get_locale()
    city = (await catalogs.get_cities([draft.city_id], language)).get(draft.city_id)
    if city is None or not city.is_active:
        raise CatalogItemInvalidError("city_id")
    district_id = draft.district_id
    if district_id is not None:
        district = (await catalogs.get_districts([district_id], language)).get(district_id)
        if district is None or not district.is_active:
            raise CatalogItemInvalidError("district_id")
    else:
        district_id = await catalogs.resolve_district(draft.city_id, draft.lat, draft.lng)
    if draft.category_ids:
        categories = await catalogs.get_categories(draft.category_ids, language)
        if any(
            category_id not in categories or not categories[category_id].is_active
            for category_id in draft.category_ids
        ):
            raise CatalogItemInvalidError("category_ids")
    return replace(draft, district_id=district_id)
