from uuid import UUID

from app.common.contracts.people import PersonReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.blocks.application.dto import BlockEntryDto, BlockEntryPageDto
from app.modules.blocks.domain.interfaces.repositories import BlockRepository

SORT_KEY = "created_at"


class ListBlocksUseCase:
    """`blocks_list_blocks` (blocks.yaml; BRQ-11 S3 step 2; BRQ-09 R4).

    Only the caller's own blocks, newest first by default; the only sort key is `created_at`
    (anything else is `INVALID_SORT_KEY`). The people of the page come from one
    `PersonReader.get_person_refs` call; a person who is missing (erased between the two reads)
    is dropped from the page without failing it. Read only; no clock.
    """

    def __init__(self, blocks: BlockRepository, people: PersonReader) -> None:
        self._blocks = blocks
        self._people = people

    async def execute(self, user_id: UUID, request: BaseListRequest) -> BlockEntryPageDto:
        if request.sort_key != SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [SORT_KEY])
        rows = await self._blocks.list_by_blocker(
            user_id,
            newest_first=request.sorting_method == SortingMethod.DESC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._blocks.count_by_blocker(user_id)
        people = await self._people.get_person_refs([row.blocked_id for row in rows])
        return BlockEntryPageDto(
            items=tuple(
                BlockEntryDto(block=row, blocked_user=people[row.blocked_id])
                for row in rows
                if row.blocked_id in people
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
