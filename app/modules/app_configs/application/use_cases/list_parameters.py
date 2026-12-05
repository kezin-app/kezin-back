from app.common.pagination.schemas import PaginationParams
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.app_configs.application.dto import AdminAppParameterPageDto
from app.modules.app_configs.domain.interfaces.repositories import AdminAppParameterRepository


class ListParametersUseCase:
    """`admin_app_configs_list_parameters` (app_configs.admin.yaml; BRQ-04 S1.5, A14).

    Roles: super_admin, admin, moderator, support (read-only). Sorted by `key` only (else
    `INVALID_SORT_KEY`). Not access-logged: the config is not personal data. No commit.
    """

    def __init__(self, parameters: AdminAppParameterRepository) -> None:
        self._parameters = parameters

    async def execute(self, request: PaginationParams) -> AdminAppParameterPageDto:
        rows, total = await self._parameters.list_page(
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        return AdminAppParameterPageDto(
            items=tuple(rows),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
