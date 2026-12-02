from collections.abc import Mapping, Sequence
from datetime import date
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaReader
from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.places.application.dto import ListPlacesQuery, PlaceCardDto, PlaceCardPageDto
from app.modules.places.application.mappers.place_card_mapper import (
    cover_image,
    exception_window,
    place_card,
)
from app.modules.places.domain.entities import HoursException, PlaceFilters
from app.modules.places.domain.exceptions import CityInvalidError, PlaceQueryInvalidError
from app.modules.places.domain.interfaces.repositories import PlaceListRepository, PlaceRepository
from app.modules.places.domain.rules.list_sorting import (
    DISTANCE_SORT_KEY,
    PLACE_SORT_KEYS,
    POPULARITY_SORT_KEY,
    round_near_point,
)

_EMPTY_CITY = CatalogItemValue(id=UUID(int=0), name="", slug="", is_active=False)


class ListPlacesUseCase:
    """`places_list_places` (places.yaml; BRQ-04 S7.1, S7.2, S7.5, R13, R14, A19; BRQ-03 A12).

    Guest-callable. Only active places of one city (the default city when omitted). Sort keys:
    `popularity` (default; upcoming Published Public Events, ties by name), `distance` (from the
    near point rounded to 2 decimals, else the city centre) and `name`. Without an explicit
    `sorting_method` each key uses its natural direction: popularity descending, distance and
    name ascending. Popularity loads every matching id (the launch catalog is a few hundred
    places), sorts them in memory and cuts the page; the other keys sort and cut in SQL.

    Read order: city check, ids, event counts, place rows, covers, exceptions, catalog names,
    images. Nothing is written and the clock is not read: `on_date`, `start_at` and `end_at`
    come from the request. The near point is a bound query value and is never logged or stored.
    """

    def __init__(
        self,
        places: PlaceRepository,
        place_lists: PlaceListRepository,
        catalogs: CatalogReader,
        activity: EventActivityReader,
        media: MediaReader,
    ) -> None:
        self._places = places
        self._place_lists = place_lists
        self._catalogs = catalogs
        self._activity = activity
        self._media = media

    async def execute(self, query: ListPlacesQuery) -> PlaceCardPageDto:
        request = query.request
        if request.sort_key not in PLACE_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(PLACE_SORT_KEYS))
        self._validate(query)
        language = get_locale()
        city_id = query.city_id or await self._catalogs.get_default_city_id()
        city = (await self._catalogs.get_cities([city_id], language)).get(city_id)
        if city is None or not city.is_active:
            raise CityInvalidError()
        filters = PlaceFilters(
            city_id=city_id,
            kind=query.kind,
            category_id=query.category_id,
            query=query.q.strip() if query.q else None,
            language=language,
        )
        descending = self._descending(request.sort_key, query.sorting_method)
        offset = pagination_offset(request)
        total = await self._place_lists.count(filters)
        counts: Mapping[UUID, int]
        if request.sort_key == POPULARITY_SORT_KEY:
            everything = await self._place_lists.list_ids_by_name(
                filters, descending=False, offset=0, limit=None
            )
            counts = await self._activity.count_upcoming_public_events_by_place(everything)
            ranked = sorted(
                everything, key=lambda place_id: counts.get(place_id, 0), reverse=descending
            )
            page_ids = ranked[offset : offset + request.limit]
        elif request.sort_key == DISTANCE_SORT_KEY:
            near_lat, near_lng = await self._near_point(query, city_id)
            page_ids = await self._place_lists.list_ids_by_distance(
                filters,
                near_lat=near_lat,
                near_lng=near_lng,
                descending=descending,
                offset=offset,
                limit=request.limit,
            )
            counts = await self._activity.count_upcoming_public_events_by_place(page_ids)
        else:
            page_ids = await self._place_lists.list_ids_by_name(
                filters, descending=descending, offset=offset, limit=request.limit
            )
            counts = await self._activity.count_upcoming_public_events_by_place(page_ids)
        items = await self._cards(page_ids, counts, query, language)
        return PlaceCardPageDto(
            items=items,
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )

    @staticmethod
    def _validate(query: ListPlacesQuery) -> None:
        if (query.near_lat is None) != (query.near_lng is None):
            raise PlaceQueryInvalidError("near_lat" if query.near_lat is None else "near_lng")
        if (query.start_at is None) != (query.end_at is None):
            raise PlaceQueryInvalidError("end_at" if query.end_at is None else "start_at")
        if query.start_at and query.end_at and query.end_at <= query.start_at:
            raise PlaceQueryInvalidError("end_at")

    @staticmethod
    def _descending(sort_key: str, sorting_method: SortingMethod | None) -> bool:
        if sorting_method is None:
            return sort_key == POPULARITY_SORT_KEY
        return sorting_method == SortingMethod.DESC

    async def _near_point(self, query: ListPlacesQuery, city_id: UUID) -> tuple[float, float]:
        if query.near_lat is not None and query.near_lng is not None:
            return round_near_point(query.near_lat, query.near_lng)
        bbox = await self._catalogs.get_city_bbox(city_id)
        if bbox is None:
            raise CityInvalidError()
        min_lng, min_lat, max_lng, max_lat = bbox
        return (min_lat + max_lat) / 2, (min_lng + max_lng) / 2

    async def _cards(
        self,
        place_ids: Sequence[UUID],
        counts: Mapping[UUID, int],
        query: ListPlacesQuery,
        language: str,
    ) -> tuple[PlaceCardDto, ...]:
        if not place_ids:
            return ()
        records = await self._places.get_places(place_ids)
        covers = await self._places.get_covers(place_ids)
        window = exception_window(query.on_date, query.start_at, query.end_at)
        exceptions: Mapping[UUID, Mapping[date, HoursException]] = (
            await self._places.get_exceptions(place_ids, *window) if window else {}
        )
        cities = await self._catalogs.get_cities(
            list({record.city_id for record in records.values()}), language
        )
        districts = await self._catalogs.get_districts(
            list({r.district_id for r in records.values() if r.district_id}), language
        )
        images = await self._media.get_images([cover.media_id for cover in covers.values()])
        return tuple(
            place_card(
                record,
                language=language,
                cover=cover_image(covers.get(record.id), images, language),
                city=cities.get(record.city_id, _EMPTY_CITY),
                district=districts.get(record.district_id) if record.district_id else None,
                upcoming_events_count=counts.get(record.id, 0),
                on_date=query.on_date,
                start_at=query.start_at,
                end_at=query.end_at,
                exceptions=exceptions.get(record.id, {}),
            )
            for place_id in place_ids
            if (record := records.get(place_id)) is not None
        )
