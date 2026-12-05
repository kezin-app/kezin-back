from app.common.pagination.schemas import SortingMethod
from app.modules.reports.application.dto import AdminReplyTemplatePageDto
from app.modules.reports.application.mappers.admin_reply_template_mapper import (
    admin_reply_template,
)
from app.modules.reports.domain.enums import ReplyTemplatePurpose
from app.modules.reports.domain.interfaces.repositories import ReplyTemplateRepository


class ListAdminReplyTemplatesUseCase:
    """`admin_reports_list_reply_templates` (reports.admin.yaml; BRQ-13 S1 step 5, S9 steps
    3-4; BRQ-11 A8).

    Roles: super_admin, admin, moderator, support. The latest active version of each template
    in the request language. Sort key `position` (default). Reads only.
    """

    def __init__(self, templates: ReplyTemplateRepository) -> None:
        self._templates = templates

    async def execute(
        self,
        purposes: tuple[ReplyTemplatePurpose, ...],
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminReplyTemplatePageDto:
        records, total = await self._templates.list_active(
            purposes,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        return AdminReplyTemplatePageDto(
            items=tuple(admin_reply_template(record) for record in records), total_items=total
        )
