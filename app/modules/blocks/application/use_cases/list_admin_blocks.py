from uuid import UUID

from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.blocks.application.dto import AdminBlockItemDto, AdminBlockPageDto
from app.modules.blocks.domain.entities import BlockDirection
from app.modules.blocks.domain.interfaces.repositories import BlockRepository

SORT_KEY = "created_at"


class ListAdminBlocksUseCase:
    """`admin_blocks_list_blocks` (blocks.admin.yaml; BRQ-13 S3 step 2, R7; BRQ-11 R6, 4.7).

    The current blocks made by (`by`) or against (`against`) a user, newest first by default; the
    only sort key is `created_at`. The `blocks_view` access entry is written first, in its own
    committed unit of work (DEC-C12), so the read never runs unaudited. Neither party is told.
    Both parties of the page come from one `PersonReader.get_person_refs` call; a row whose
    party is missing (erased between the two reads) is dropped without failing the page. Reads
    only; staff cannot create or remove blocks.
    """

    def __init__(
        self, blocks: BlockRepository, people: PersonReader, audit: AdminAuditContext
    ) -> None:
        self._blocks = blocks
        self._people = people
        self._audit = audit

    async def execute(
        self,
        principal: StaffPrincipal,
        user_id: UUID,
        direction: BlockDirection,
        request: BaseListRequest,
    ) -> AdminBlockPageDto:
        if request.sort_key != SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [SORT_KEY])
        await audit_access(
            self._audit,
            principal,
            access_kind="blocks_view",
            object_type="user",
            object_id=user_id,
            reason=None,
            details={"direction": direction.value},
        )
        rows = await self._blocks.list_blocks(
            user_id,
            direction=direction,
            newest_first=request.sorting_method == SortingMethod.DESC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._blocks.count_blocks(user_id, direction=direction)
        people = await self._people.get_person_refs(
            {party for row in rows for party in (row.blocker_id, row.blocked_id)}
        )
        return AdminBlockPageDto(
            items=tuple(
                AdminBlockItemDto(
                    block=row, blocker=people[row.blocker_id], blocked=people[row.blocked_id]
                )
                for row in rows
                if row.blocker_id in people and row.blocked_id in people
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
