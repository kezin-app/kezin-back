from datetime import datetime, timedelta
from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.feed_preferences import FeedPreferences, FeedPreferencesReader
from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.events.application.dto import FeedQueryDto
from app.modules.events.domain.entities import FeedCriteria, FeedRanking, GeoPoint
from app.modules.events.domain.enums import FeedMode, FeedSortKey
from app.modules.events.domain.exceptions import CityInvalidError

# A started event stays listed for this long (BRQ-03 R1).
STARTED_GRACE = timedelta(minutes=30)
FEED_SORT_KEYS = [key.value for key in FeedSortKey]


async def build_event_selection(
    *,
    query: FeedQueryDto,
    viewer_id: UUID | None,
    now: datetime,
    ranked: bool,
    search: bool = False,
    catalogs: CatalogReader,
    blocks: BlockReader,
    preferences: FeedPreferencesReader,
) -> FeedCriteria:
    """The one selection behind the feed, its count and search (BRQ-03 R1-R6, S5, S6).

    The city defaults to the user's profile city, then to the default city. The users who blocked
    the viewer never appear as organizers (one direction only, BRQ-12 R2). With `ranked`, a
    personalized request orders by interest match and proximity, and `district_id` is then a
    ranking input; in every other case `district_id` is a filter. A search never ranks by profile
    or groups by time: relevance puts title matches before description matches, then start time.
    Nothing here reads gender or age.
    """
    sort_key = _resolve_sort_key(query.sort_key) if ranked or search else None
    stored = await preferences.get_feed_preferences(viewer_id) if viewer_id is not None else None
    city_id = await _resolve_city(query.city_id, stored, catalogs)
    mode = stored.mode if stored is not None else (query.mode or FeedMode.PERSONALIZED.value)
    interest_ids = stored.interest_ids if stored is not None else query.ranking_interest_ids
    personalized = mode == FeedMode.PERSONALIZED.value
    if sort_key is None:
        sort_key = FeedSortKey.RELEVANCE if personalized else FeedSortKey.START_AT
    ranking = None
    if ranked and not search and personalized and sort_key is FeedSortKey.RELEVANCE:
        ranking = FeedRanking(
            interest_ids=tuple(interest_ids),
            district_id=query.district_id,
            near=_near_point(query),
        )
    blockers = await blocks.get_blocker_ids(viewer_id) if viewer_id is not None else frozenset()
    return FeedCriteria(
        city_id=city_id,
        now=now,
        starts_after=now - STARTED_GRACE,
        excluded_organizer_ids=frozenset(blockers),
        category_ids=query.category_ids,
        languages=query.languages,
        date_from=query.date_from,
        date_to=query.date_to,
        district_id=None if ranking is not None else query.district_id,
        query=query.query,
        ranking=ranking,
        group_by_time=not search,
        title_match_first=search and sort_key is FeedSortKey.RELEVANCE,
    )


def _resolve_sort_key(sort_key: str | None) -> FeedSortKey | None:
    if sort_key is None:
        return None
    try:
        return FeedSortKey(sort_key)
    except ValueError:
        raise InvalidSortKeyError(sort_key, FEED_SORT_KEYS) from None


async def _resolve_city(
    requested: UUID | None, stored: FeedPreferences | None, catalogs: CatalogReader
) -> UUID:
    city_id = requested
    if city_id is None and stored is not None:
        city_id = stored.city_id
    if city_id is None:
        return await catalogs.get_default_city_id()
    city = (await catalogs.get_cities([city_id], get_locale())).get(city_id)
    if city is None or not city.is_active:
        raise CityInvalidError()
    return city_id


def _near_point(query: FeedQueryDto) -> GeoPoint | None:
    if query.near_lat is None or query.near_lng is None:
        return None
    return GeoPoint(latitude=query.near_lat, longitude=query.near_lng)
