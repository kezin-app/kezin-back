import asyncio
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.common.contracts.people import PersonRefValue
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.modules.blocks.application.use_cases.list_blocks import ListBlocksUseCase
from app.modules.blocks.domain.entities import Block

ME = uuid4()
FIRST, SECOND, ERASED = uuid4(), uuid4(), uuid4()


def _block(blocked: UUID, day: int) -> Block:
    return Block(uuid4(), ME, blocked, datetime(2026, 11, day, tzinfo=UTC))


class _Blocks:
    def __init__(self, rows: list[Block], total: int) -> None:
        self.rows, self.total = rows, total
        self.calls: list[dict[str, object]] = []

    async def list_by_blocker(self, blocker_id: UUID, **kwargs: object) -> list[Block]:
        self.calls.append({"blocker_id": blocker_id, **kwargs})
        return self.rows

    async def count_by_blocker(self, blocker_id: UUID) -> int:
        return self.total


class _People:
    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {
            user_id: PersonRefValue(user_id, "Name", None, False, False)
            for user_id in user_ids
            if user_id != ERASED
        }


def _run(blocks: _Blocks, **values: object):
    request = BaseListRequest.model_validate({"sort_key": "created_at", **values})
    return asyncio.run(ListBlocksUseCase(blocks, _People()).execute(ME, request))  # type: ignore[arg-type]


def test_the_page_is_newest_first_by_default_and_carries_each_person() -> None:
    blocks = _Blocks([_block(SECOND, 2), _block(FIRST, 1)], total=2)

    page = _run(blocks)

    assert [item.blocked_user.user_id for item in page.items] == [SECOND, FIRST]
    assert blocks.calls[0]["newest_first"] is True
    assert (blocks.calls[0]["offset"], blocks.calls[0]["limit"]) == (0, 20)
    assert page.pagination.total_items == 2


def test_ascending_and_paging_reach_the_repository() -> None:
    blocks = _Blocks([], total=45)

    page = _run(blocks, sorting_method="asc", page_number=3, limit=10)

    assert blocks.calls[0]["newest_first"] is False
    assert (blocks.calls[0]["offset"], blocks.calls[0]["limit"]) == (20, 10)
    assert page.pagination.total_pages == 5


def test_a_person_who_is_gone_is_dropped_from_the_page() -> None:
    page = _run(_Blocks([_block(ERASED, 2), _block(FIRST, 1)], total=2))

    assert [item.blocked_user.user_id for item in page.items] == [FIRST]


def test_any_other_sort_key_is_invalid() -> None:
    with pytest.raises(InvalidSortKeyError):
        _run(_Blocks([], 0), sort_key="name")
