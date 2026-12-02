from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import BaseListRequest, SortingMethod, build_base_list_request
from app.core.database import get_db
from app.modules.requests.application.use_cases.get_request import GetRequestUseCase
from app.modules.requests.application.use_cases.get_request_summary import (
    GetRequestSummaryUseCase,
)
from app.modules.requests.application.use_cases.list_requests import ListRequestsUseCase
from app.modules.requests.infrastructure.persistence.sqlalchemy_request_repository import (
    SqlAlchemyRequestRepository,
)


def get_request_repository(session: AsyncSession = Depends(get_db)) -> SqlAlchemyRequestRepository:
    return SqlAlchemyRequestRepository(session)


def list_requests_use_case(
    requests: SqlAlchemyRequestRepository = Depends(get_request_repository),
) -> ListRequestsUseCase:
    return ListRequestsUseCase(requests)


def get_request_summary_use_case(
    requests: SqlAlchemyRequestRepository = Depends(get_request_repository),
) -> GetRequestSummaryUseCase:
    return GetRequestSummaryUseCase(requests)


def get_request_use_case(
    requests: SqlAlchemyRequestRepository = Depends(get_request_repository),
) -> GetRequestUseCase:
    return GetRequestUseCase(requests)


def request_list_params(
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: Annotated[
        str,
        Query(min_length=1, description="Column to sort by. Invalid -> INVALID_SORT_KEY (422)."),
    ] = "created_at",
) -> BaseListRequest:
    return build_base_list_request(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )


RequestListDep = Annotated[BaseListRequest, Depends(request_list_params)]
ListRequestsUseCaseDep = Annotated[ListRequestsUseCase, Depends(list_requests_use_case)]
GetRequestSummaryUseCaseDep = Annotated[
    GetRequestSummaryUseCase, Depends(get_request_summary_use_case)
]
GetRequestUseCaseDep = Annotated[GetRequestUseCase, Depends(get_request_use_case)]
