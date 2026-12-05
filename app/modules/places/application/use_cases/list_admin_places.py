from dataclasses import replace

from app.common.clock import Clock, utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.media import MediaReader
from app.common.localization.service import get_locale
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.places.application.dto import AdminPlaceListPageDto, ListAdminPlacesQuery
from app.modules.places.application.mappers.admin_place_mapper import admin_list_item
from app.modules.places.domain.entities import AdminPlaceFilter
from app.modules.places.domain.interfaces.repositories import (
    AdminPlaceRepository,
    PlaceRepository,
)
from app.modules.places.domain.rules.checked_at import local_today, stale_before
from app.modules.places.domain.rules.localized_text import localized_text


class ListAdminPlacesUseCase:
    """`admin_places_list_places` (places.admin.yaml; BRQ-13 S6 steps 1-3; BRQ-04 R14).

    Roles: super_admin, admin, moderator, support. Places of any state, sorted by `name`
    (default), `checked_at` or `updated_at` (else `INVALID_SORT_KEY`). `not_checked_90_days` is
    computed from `checked_at` and today's local date at read time; nothing is stored.
    """

    def __init__(
        self,
        places: PlaceRepository,
        admin_places: AdminPlaceRepository,
        catalogs: CatalogReader,
        media: MediaReader,
        clock: Clock = utc_now,
    ) -> None:
        self._places = places
        self._admin_places = admin_places
        self._catalogs = catalogs
        self._media = media
        self._clock = clock

    async def execute(self, query: ListAdminPlacesQuery) -> AdminPlaceListPageDto:
        language = get_locale()
        today = local_today(self._clock())
        request = query.request
        rows, total = await self._admin_places.list_page(
            AdminPlaceFilter(
                city_id=query.city_id,
                district_id=query.district_id,
                category_id=query.category_id,
                kind=query.kind,
                state=query.state,
                query=query.q.strip() if query.q and query.q.strip() else None,
                not_checked=query.not_checked_90_days,
                stale_before=stale_before(today),
                language=language,
            ),
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        district_ids = [row.district_id for row in rows if row.district_id is not None]
        districts = (
            await self._catalogs.get_districts(district_ids, language) if district_ids else {}
        )
        covers = await self._places.get_covers([row.id for row in rows])
        images = await self._media.get_images([cover.media_id for cover in covers.values()])
        items = []
        for row in rows:
            cover = covers.get(row.id)
            image = images.get(cover.media_id) if cover else None
            if image is not None and cover is not None:
                image = replace(image, alt_text=localized_text(cover.alt_text, language))
            items.append(
                admin_list_item(
                    row,
                    language=language,
                    district=districts.get(row.district_id) if row.district_id else None,
                    cover=image,
                    today=today,
                )
            )
        return AdminPlaceListPageDto(
            items=tuple(items),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
