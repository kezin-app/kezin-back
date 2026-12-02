from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.audits.application.dto import ActionEntriesPageDto
from app.modules.audits.application.mappers.audit_actor_mapper import load_people
from app.modules.audits.application.mappers.audit_entry_mapper import action_entry_dto
from app.modules.audits.domain.entities import AUDIT_SORT_KEYS, ActionEntryFilter
from app.modules.audits.domain.interfaces.repositories import AuditReadRepository


class ListActionEntriesUseCase:
    """`admin_audits_list_action_entries` (BRQ-13 R6, AC6). Read only; action-log reads are not
    access-logged (audits-design.md). Actor names come from `PersonReader`."""

    def __init__(self, repository: AuditReadRepository, people: PersonReader) -> None:
        self._repository = repository
        self._people = people

    async def execute(
        self, entry_filter: ActionEntryFilter, request: BaseListRequest
    ) -> ActionEntriesPageDto:
        if request.sort_key not in AUDIT_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(AUDIT_SORT_KEYS))
        rows = await self._repository.list_action_entries(
            entry_filter,
            offset=pagination_offset(request),
            limit=request.limit,
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
        )
        total = await self._repository.count_action_entries(entry_filter)
        people = await load_people(self._people, [row.entry.actor_id for row in rows])
        return ActionEntriesPageDto(
            items=[action_entry_dto(row, people) for row in rows],
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
