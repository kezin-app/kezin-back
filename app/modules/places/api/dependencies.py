from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaReader
from app.common.pagination.schemas import SortingMethod
from app.core.database import get_db
from app.core.dependencies import (
    get_catalog_reader,
    get_event_activity_reader,
    get_media_reader,
)
from app.modules.places.application.use_cases.list_places import ListPlacesUseCase
from app.modules.places.infrastructure.persistence.sqlalchemy_place_list_repository import (
    SqlAlchemyPlaceListRepository,
)
from app.modules.places.infrastructure.persistence.sqlalchemy_place_repository import (
    SqlAlchemyPlaceRepository,
)

SORTING_METHOD_PARAMETER = "sorting_method"


def explicit_sorting_method(
    request: Request,
    sorting_method: Annotated[
        SortingMethod,
        Query(
            description=(
                "Direction. When omitted each sort key uses its natural direction: popularity "
                "descending, distance and name ascending."
            ),
        ),
    ] = SortingMethod.DESC,
) -> SortingMethod | None:
    """The direction the client sent, or None: the contract default (`desc`) would put the
    farthest place first for `distance`, so the use case picks the natural direction instead."""
    return sorting_method if SORTING_METHOD_PARAMETER in request.query_params else None


ExplicitSortingMethodDep = Annotated[SortingMethod | None, Depends(explicit_sorting_method)]


def list_places_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
) -> ListPlacesUseCase:
    return ListPlacesUseCase(
        SqlAlchemyPlaceRepository(session),
        SqlAlchemyPlaceListRepository(session),
        catalogs,
        activity,
        media,
    )


ListPlacesUseCaseDep = Annotated[ListPlacesUseCase, Depends(list_places_use_case)]
