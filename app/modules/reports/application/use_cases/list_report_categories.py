from app.common.localization.service import translate
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.reports.application.dto import ReportCategoryDto, ReportCategoryPageDto
from app.modules.reports.domain.enums import TargetType
from app.modules.reports.domain.rules.categories_listing import (
    CATEGORY_SORT_KEYS,
    EMERGENCY_HINT_CATEGORY,
    IMAGE_RIGHTS_CATEGORY,
    selectable_categories,
)


class ListReportCategoriesUseCase:
    """`reports_list_categories` (reports.yaml; BRQ-11 S1 step 2, R1, A5, A12, AC2; BRQ-01 A6).

    Guest-callable. No table: the server matrix of categories per target type (Decision
    Q-REPORTS-2), r10 never, named by the keys `report_category_<code>` in the request language.
    Sort key `position` (r1..r17); any other is INVALID_SORT_KEY.
    """

    async def execute(
        self, target_type: TargetType, request: BaseListRequest
    ) -> ReportCategoryPageDto:
        if request.sort_key not in CATEGORY_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(CATEGORY_SORT_KEYS))
        categories = selectable_categories(target_type)
        if request.sorting_method == SortingMethod.DESC:
            categories = tuple(reversed(categories))
        offset = pagination_offset(request)
        page = categories[offset : offset + request.limit]
        return ReportCategoryPageDto(
            items=tuple(
                ReportCategoryDto(
                    code=category,
                    label=translate(f"report_category_{category.value}"),
                    shows_emergency_hint=category is EMERGENCY_HINT_CATEGORY,
                    allows_image_rights_claim=category is IMAGE_RIGHTS_CATEGORY,
                )
                for category in page
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=len(categories)
            ),
        )
