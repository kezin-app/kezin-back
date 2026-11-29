from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import BaseListRequest, SortingMethod, build_base_list_request
from app.core.database import get_db
from app.modules.catalogs.application.use_cases.list_cities import ListCitiesUseCase
from app.modules.catalogs.application.use_cases.list_languages import ListLanguagesUseCase
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyCatalogRepository,
)


def get_catalog_list_params(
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
    ] = "position",
) -> BaseListRequest:
    """The shared list parameters with the catalog defaults: curated `position`, ascending.

    The contract's generic defaults (`created_at`, `desc`) name a column the catalogs lists do
    not have; the operation descriptions make `position` the default sort key.
    """
    return build_base_list_request(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )


CatalogListDep = Annotated[BaseListRequest, Depends(get_catalog_list_params)]


def list_cities_use_case(session: AsyncSession = Depends(get_db)) -> ListCitiesUseCase:
    return ListCitiesUseCase(SqlAlchemyCatalogRepository(session))


ListCitiesUseCaseDep = Annotated[ListCitiesUseCase, Depends(list_cities_use_case)]


def list_languages_use_case() -> ListLanguagesUseCase:
    return ListLanguagesUseCase()


ListLanguagesUseCaseDep = Annotated[ListLanguagesUseCase, Depends(list_languages_use_case)]
