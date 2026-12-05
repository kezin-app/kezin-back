import asyncio
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.people import PersonRefValue
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.modules.blocks.application.use_cases import list_admin_blocks
from app.modules.blocks.application.use_cases.list_admin_blocks import ListAdminBlocksUseCase
from app.modules.blocks.domain.entities import Block, BlockDirection

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.SUPPORT, 1)
USER = uuid4()
FIRST, SECOND, ERASED = uuid4(), uuid4(), uuid4()


def _block(blocker: UUID, blocked: UUID, day: int) -> Block:
    return Block(uuid4(), blocker, blocked, datetime(2026, 11, day, tzinfo=UTC))


class _Blocks:
    def __init__(self, rows: list[Block], total: int, journal: list[str]) -> None:
        self.rows, self.total, self.journal = rows, total, journal
        self.calls: list[dict[str, object]] = []

    async def list_blocks(self, user_id: UUID, **kwargs: object) -> list[Block]:
        self.journal.append("read")
        self.calls.append({"user_id": user_id, **kwargs})
        return self.rows

    async def count_blocks(self, user_id: UUID, *, direction: BlockDirection) -> int:
        return self.total


class _People:
    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {
            user_id: PersonRefValue(user_id, "Name", None, False, False)
            for user_id in user_ids
            if user_id != ERASED
        }


@pytest.fixture
def audits(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    recorded: list[dict[str, Any]] = []

    async def fake_audit_access(context: object, principal: object, **entry: Any) -> UUID:
        recorded.append({"principal": principal, **entry})
        return uuid4()

    monkeypatch.setattr(list_admin_blocks, "audit_access", fake_audit_access)
    return recorded


def _run(blocks: _Blocks, direction: BlockDirection = BlockDirection.BY, **values: object):
    request = BaseListRequest.model_validate({"sort_key": "created_at", **values})
    use_case = ListAdminBlocksUseCase(blocks, _People(), object())  # type: ignore[arg-type]
    return asyncio.run(use_case.execute(STAFF, USER, direction, request))


def test_the_access_is_logged_before_the_read_and_both_parties_are_returned(
    audits: list[dict[str, Any]],
) -> None:
    journal: list[str] = []
    blocks = _Blocks([_block(USER, SECOND, 2), _block(USER, FIRST, 1)], 2, journal)

    page = _run(blocks)

    assert audits == [
        {
            "principal": STAFF,
            "access_kind": "blocks_view",
            "object_type": "user",
            "object_id": USER,
            "reason": None,
            "details": {"direction": "by"},
        }
    ]
    assert journal == ["read"]
    assert [(item.blocker.user_id, item.blocked.user_id) for item in page.items] == [
        (USER, SECOND),
        (USER, FIRST),
    ]
    assert blocks.calls[0]["direction"] is BlockDirection.BY
    assert blocks.calls[0]["newest_first"] is True
    assert page.pagination.total_items == 2


def test_against_ascending_and_paging_reach_the_repository(audits: list[dict[str, Any]]) -> None:
    blocks = _Blocks([], 45, [])

    page = _run(blocks, BlockDirection.AGAINST, sorting_method="asc", page_number=3, limit=10)

    assert blocks.calls[0]["direction"] is BlockDirection.AGAINST
    assert blocks.calls[0]["newest_first"] is False
    assert (blocks.calls[0]["offset"], blocks.calls[0]["limit"]) == (20, 10)
    assert page.pagination.total_pages == 5
    assert audits[0]["details"] == {"direction": "against"}


def test_a_row_whose_party_is_gone_is_dropped(audits: list[dict[str, Any]]) -> None:
    page = _run(_Blocks([_block(ERASED, USER, 2), _block(FIRST, USER, 1)], 2, []))

    assert [item.blocker.user_id for item in page.items] == [FIRST]


def test_any_other_sort_key_is_invalid_and_nothing_is_read(audits: list[dict[str, Any]]) -> None:
    blocks = _Blocks([], 0, [])

    with pytest.raises(InvalidSortKeyError):
        _run(blocks, sort_key="name")
    assert blocks.calls == []
    assert audits == []


def test_a_failed_audit_write_stops_the_read(monkeypatch: pytest.MonkeyPatch) -> None:
    async def failing(*args: object, **kwargs: object) -> UUID:
        raise RuntimeError("audit down")

    monkeypatch.setattr(list_admin_blocks, "audit_access", failing)
    blocks = _Blocks([], 0, [])

    with pytest.raises(RuntimeError):
        _run(blocks)
    assert blocks.calls == []
