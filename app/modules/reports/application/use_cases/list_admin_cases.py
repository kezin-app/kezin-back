from app.common.contracts.people import PersonReader
from app.common.pagination.schemas import SortingMethod
from app.modules.reports.application.dto import AdminCasePageDto
from app.modules.reports.application.mappers.admin_case_list_mapper import admin_case_list_item
from app.modules.reports.domain.entities import AdminCaseFilter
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
        items = tuple(admin_case_list_item(entry, people) for entry in entries)
        return AdminCasePageDto(items=items, total_items=total)
