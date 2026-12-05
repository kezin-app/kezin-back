from app.common.contracts.people import PersonReader
from app.common.localization.service import translate
from app.common.pagination.schemas import SortingMethod
from app.modules.reports.application.dto import AdminCaseListItemDto, AdminCasePageDto
from app.modules.reports.domain.entities import AdminCaseFilter
from app.modules.reports.domain.enums import TargetType
from app.modules.reports.domain.interfaces.repositories import AdminQueueRepository


class ListAdminCasesUseCase:
    """`admin_reports_list_cases` (reports.admin.yaml; BRQ-13 S1 step 3, S3 step 2, A3, S9
    step 2; BRQ-11 R4).

    Roles: super_admin, admin, moderator, support. Sort keys `created_at` (default), `due_at`.
    Reads only.
    """

    def __init__(self, cases: AdminQueueRepository, people: PersonReader) -> None:
        self._cases = cases
        self._people = people

    async def execute(
        self,
        filters: AdminCaseFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminCasePageDto:
        entries, total = await self._cases.list_cases(
            filters,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        person_ids = {
            user_id
            for entry in entries
            for user_id in (entry.reporter_user_id, entry.target_owner_user_id)
            if user_id is not None
        }
        people = await self._people.get_person_refs(person_ids) if person_ids else {}
        items = tuple(
            AdminCaseListItemDto(
                case_id=entry.case_id,
                case_number=entry.case_number,
                case_group_id=entry.case_group_id,
                kind=entry.kind,
                status=entry.status.value,
                outcome=entry.outcome,
                category=entry.category,
                severity=entry.severity,
                target_type=entry.target_type,
                target_id=entry.target_id,
                target_title=entry.target_title
                or (
                    translate("report_target_platform")
                    if entry.target_type is TargetType.PLATFORM
                    else entry.case_number
                ),
                reporter=None
                if entry.reporter_user_id is None
                else people.get(entry.reporter_user_id),
                target_owner=(
                    None
                    if entry.target_owner_user_id is None
                    else people.get(entry.target_owner_user_id)
                ),
                is_bad_faith=entry.is_bad_faith,
                created_at=entry.created_at,
                due_at=entry.due_at,
            )
            for entry in entries
        )
        return AdminCasePageDto(items=items, total_items=total)
