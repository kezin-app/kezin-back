from collections.abc import Sequence
from uuid import UUID

from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.text_screening import (
    ScreenedText,
    ScreeningVerdict,
    TextScreeningService,
)
from app.modules.users.domain.exceptions import (
    CatalogItemInvalidError,
    DisplayNameNotAllowedError,
    InvalidDisplayNameError,
)
from app.modules.users.domain.rules.display_name import normalize_display_name

_DISPLAY_NAME_FIELD = "display_name"


async def validate_profile_fields(
    screening: TextScreeningService,
    catalogs: CatalogReader,
    *,
    display_name: str | None,
    city_id: UUID | None,
    interest_ids: Sequence[UUID] | None,
    language: str,
) -> str | None:
    """Checks the profile fields registration and the profile edit share (BRQ-01 R11, A16;
    BRQ-02 S4.1) and returns the trimmed display name; a `None` field was not given.

    The name is trimmed, then 2-40 characters (INVALID_DISPLAY_NAME), then screened against the
    Community Rules (DISPLAY_NAME_NOT_ALLOWED). The city, then the interests, must be active
    catalog items (CATALOG_ITEM_INVALID). Reads only; writes nothing.
    """
    name = None if display_name is None else await _screened_display_name(screening, display_name)
    if city_id is not None:
        await _require_city(catalogs, city_id, language)
    if interest_ids:
        await _require_interests(catalogs, interest_ids, language)
    return name


async def _screened_display_name(screening: TextScreeningService, raw: str) -> str:
    name = normalize_display_name(raw)
    if name is None:
        raise InvalidDisplayNameError()
    result = await screening.screen([ScreenedText(field=_DISPLAY_NAME_FIELD, text=name)])
    if result.verdict is not ScreeningVerdict.PASS:
        raise DisplayNameNotAllowedError(rule_reference=result.rule_code)
    return name


async def _require_city(catalogs: CatalogReader, city_id: UUID, language: str) -> None:
    city = (await catalogs.get_cities([city_id], language)).get(city_id)
    if city is None or not city.is_active:
        raise CatalogItemInvalidError(field_name="city_id")


async def _require_interests(
    catalogs: CatalogReader, interest_ids: Sequence[UUID], language: str
) -> None:
    categories = await catalogs.get_categories(list(interest_ids), language)
    if any(
        (category := categories.get(interest_id)) is None or not category.is_active
        for interest_id in interest_ids
    ):
        raise CatalogItemInvalidError(field_name="interest_ids")
