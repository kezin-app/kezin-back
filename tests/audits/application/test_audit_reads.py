import asyncio
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.common.contracts.people import PersonRefValue
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import PaginationParams
from app.modules.audits.application.use_cases.get_action_entry import GetActionEntryUseCase
from app.modules.audits.application.use_cases.list_action_entries import ListActionEntriesUseCase
from app.modules.audits.domain.entities import (
    ActionEntryFields,
    ActionEntryFilter,
    ActionEntryRecord,
)
from app.modules.audits.domain.exceptions import AuditEntryNotFoundError

ACTOR = uuid4()


def _record(actor_id: UUID | None) -> ActionEntryRecord:
    return ActionEntryRecord(
        entry=ActionEntryFields(
            id=uuid4(),
            occurred_at=datetime(2026, 12, 1, tzinfo=UTC),
            actor_kind="staff" if actor_id else "system",
            actor_id=actor_id,
            actor_role="admin" if actor_id else None,
            session_id=None,
            is_emergency=False,
            action="users.user.suspend",
            module="users",
            object_type="user",
            object_id=None,
            case_id=None,
            rule_code=None,
            reason=None,
            evidence_ref=None,
            authority_order_ref=None,
            details={},
            request_id=None,
        ),
        entry_hash="a" * 64,
    )


class FakeReadRepository:
    def __init__(self, records: list[ActionEntryRecord]) -> None:
        self.records = records

    async def list_action_entries(self, entry_filter, **_: object):  # type: ignore[no-untyped-def]
        return self.records

    async def count_action_entries(self, entry_filter: ActionEntryFilter) -> int:
        return len(self.records)

    async def get_action_entry(self, entry_id: UUID) -> ActionEntryRecord | None:
        return next((r for r in self.records if r.entry.id == entry_id), None)


class FakePeople:
    def __init__(self, deleted: bool = False, known: bool = True) -> None:
        self._deleted = deleted
        self._known = known

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        if not self._known:
            return {}
        return {
            user_id: PersonRefValue(user_id, "Anna", None, self._deleted, False)
            for user_id in user_ids
        }


def _use_case(records: list[ActionEntryRecord], **people: bool) -> ListActionEntriesUseCase:
    return ListActionEntriesUseCase(FakeReadRepository(records), FakePeople(**people))  # type: ignore[arg-type]


def test_the_actor_name_comes_from_the_person_reader() -> None:
    async def scenario() -> None:
        page = await _use_case([_record(ACTOR)]).execute(
            ActionEntryFilter(), PaginationParams(sort_key="occurred_at")
        )

        assert page.items[0].actor.display_name == "Anna"
        assert page.pagination.total_items == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("people", [{"known": False}, {"deleted": True}])
def test_a_missing_or_deleted_person_shows_no_name(people: dict[str, bool]) -> None:
    async def scenario() -> None:
        page = await _use_case([_record(ACTOR)], **people).execute(
            ActionEntryFilter(), PaginationParams(sort_key="occurred_at")
        )

        assert page.items[0].actor.display_name is None

    asyncio.run(scenario())


def test_a_system_entry_has_no_actor_name() -> None:
    async def scenario() -> None:
        page = await _use_case([_record(None)]).execute(
            ActionEntryFilter(), PaginationParams(sort_key="occurred_at")
        )

        assert page.items[0].actor.user_id is None
        assert page.items[0].actor.display_name is None

    asyncio.run(scenario())


def test_another_sort_key_is_refused() -> None:
    async def scenario() -> None:
        with pytest.raises(InvalidSortKeyError):
            await _use_case([]).execute(ActionEntryFilter(), PaginationParams(sort_key="reason"))

    asyncio.run(scenario())


def test_an_unknown_entry_is_not_found() -> None:
    async def scenario() -> None:
        with pytest.raises(AuditEntryNotFoundError):
            await GetActionEntryUseCase(FakeReadRepository([]), FakePeople()).execute(uuid4())  # type: ignore[arg-type]

    asyncio.run(scenario())
