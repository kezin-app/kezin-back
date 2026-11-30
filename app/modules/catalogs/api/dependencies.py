from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.event_activity import EventActivityReader
from app.common.pagination.schemas import BaseListRequest, SortingMethod, build_base_list_request
from app.core.database import get_db
from app.core.dependencies import get_event_activity_reader
from app.modules.catalogs.application.use_cases.list_categories import ListCategoriesUseCase
from app.modules.catalogs.application.use_cases.list_cities import ListCitiesUseCase
from app.modules.catalogs.application.use_cases.list_districts import ListDistrictsUseCase
from app.modules.catalogs.application.use_cases.list_languages import ListLanguagesUseCase
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyCatalogRepository,
)


def catalog_list_params(default_sort_key: str) -> Callable[..., BaseListRequest]:
    """The shared list parameters with the catalog defaults: `default_sort_key`, ascending.

    The contract's generic defaults (`created_at`, `desc`) name a column the catalogs lists do
    not have; each operation description names its default sort key.
    """

    def get_params(
        page_number: Annotated[int, Query(ge=1)] = 1,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.ASC,
        sort_key: Annotated[
            str,
            Query(
                min_length=1,
                description=(
                    "Column to sort by; each operation lists its allowed values. "
                    "Invalid → INVALID_SORT_KEY (422)."
                ),
            ),
        ] = default_sort_key,
    ) -> BaseListRequest:
        return build_base_list_request(
            page_number=page_number,
            limit=limit,
            sorting_method=sorting_method,
            sort_key=sort_key,
        )

    return get_params


CatalogListDep = Annotated[BaseListRequest, Depends(catalog_list_params("position"))]
DistrictListDep = Annotated[BaseListRequest, Depends(catalog_list_params("name"))]


def list_cities_use_case(session: AsyncSession = Depends(get_db)) -> ListCitiesUseCase:
    return ListCitiesUseCase(SqlAlchemyCatalogRepository(session))


ListCitiesUseCaseDep = Annotated[ListCitiesUseCase, Depends(list_cities_use_case)]


def list_languages_use_case() -> ListLanguagesUseCase:
    return ListLanguagesUseCase()


ListLanguagesUseCaseDep = Annotated[ListLanguagesUseCase, Depends(list_languages_use_case)]


def list_districts_use_case(session: AsyncSession = Depends(get_db)) -> ListDistrictsUseCase:
    return ListDistrictsUseCase(SqlAlchemyCatalogRepository(session))


ListDistrictsUseCaseDep = Annotated[ListDistrictsUseCase, Depends(list_districts_use_case)]


def list_categories_use_case(
    session: AsyncSession = Depends(get_db),
    activity: EventActivityReader = Depends(get_event_activity_reader),
) -> ListCategoriesUseCase:
    return ListCategoriesUseCase(SqlAlchemyCatalogRepository(session), activity)


ListCategoriesUseCaseDep = Annotated[ListCategoriesUseCase, Depends(list_categories_use_case)]
