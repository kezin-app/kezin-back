from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.audits.application.dto import AccessEntriesPageDto
from app.modules.audits.application.mappers.audit_actor_mapper import load_people
from app.modules.audits.application.mappers.audit_entry_mapper import access_entry_dto
from app.modules.audits.domain.entities import AUDIT_SORT_KEYS, AccessEntryFilter
from app.modules.audits.domain.interfaces.repositories import AuditReadRepository


class ListAccessEntriesUseCase:
    """`admin_audits_list_access_entries` (BRQ-13 R7). Reading the access log is itself logged:
    the `access_log_view` entry is committed before the read runs (DEC-C12), so it survives a read
    that fails and a refused entry stops the read."""

    def __init__(
        self,
        repository: AuditReadRepository,
        people: PersonReader,
        audit: AdminAuditContext,
    ) -> None:
        self._repository = repository
        self._people = people
        self._audit = audit

    async def execute(
        self,
        principal: StaffPrincipal,
        entry_filter: AccessEntryFilter,
        request: BaseListRequest,
    ) -> AccessEntriesPageDto:
        if request.sort_key not in AUDIT_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(AUDIT_SORT_KEYS))
        await audit_access(
            self._audit,
            principal,
            access_kind="access_log_view",
            object_type="audit_access_log",
            object_id=None,
            reason=None,
        )
        rows = await self._repository.list_access_entries(
            entry_filter,
            offset=pagination_offset(request),
            limit=request.limit,
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
        )
        total = await self._repository.count_access_entries(entry_filter)
        people = await load_people(self._people, [row.actor_id for row in rows])
        return AccessEntriesPageDto(
            items=[access_entry_dto(row, people) for row in rows],
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
