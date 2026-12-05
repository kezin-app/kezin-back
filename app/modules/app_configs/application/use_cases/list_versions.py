from app.common.pagination.schemas import PaginationParams
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.app_configs.application.dto import AdminAppVersionPageDto
from app.modules.app_configs.domain.interfaces.repositories import AdminAppVersionRepository


class ListVersionsUseCase:
    """`admin_app_configs_list_versions` (app_configs.admin.yaml; BRQ-01 S9, R15).

    Roles: super_admin, admin, moderator, support (read-only). Sorted by `platform` only (else
    `INVALID_SORT_KEY`). Not access-logged: the config is not personal data. No commit.
    """

    def __init__(self, versions: AdminAppVersionRepository) -> None:
        self._versions = versions

    async def execute(self, request: PaginationParams) -> AdminAppVersionPageDto:
        rows, total = await self._versions.list_page(
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        return AdminAppVersionPageDto(
            items=tuple(rows),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
