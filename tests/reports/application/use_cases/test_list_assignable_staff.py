"""The staff a case can be assigned to (BRQ-13 4.7 case.assignee, S1)."""

import asyncio
from collections.abc import Collection, Mapping, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.accounts import AccountSummary
from app.common.contracts.people import PersonRefValue
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.reports.application.use_cases.list_assignable_staff import (
    ListAssignableStaffUseCase,
)
from app.modules.reports.domain.rules.assignable_staff import is_assignable


class _Accounts:
    def __init__(self, summaries: Mapping[UUID, AccountSummary]) -> None:
        self.summaries = summaries
        self.roles: Collection[str] = ()

    async def list_staff_user_ids(self, roles: Collection[str]) -> Sequence[UUID]:
        self.roles = roles
        return [i for i, s in self.summaries.items() if s.role in roles and s.status == "active"]

    async def get_account_summaries(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, AccountSummary]:
        return {i: self.summaries[i] for i in user_ids}


class _Credentials:
    def __init__(self, states: Mapping[UUID, str]) -> None:
        self.states = states

    async def get_staff_accounts(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, StaffAccountState]:
        return {
            i: StaffAccountState("s@example.test", self.states[i], False, None)  # type: ignore[arg-type]
            for i in user_ids
            if i in self.states
        }


class _People:
    def __init__(self, names: Mapping[UUID, str]) -> None:
        self.names = names

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {
            i: PersonRefValue(i, self.names[i], None, False, False)
            for i in user_ids
            if i in self.names
        }


def _summary(user_id: UUID, role: Any, status: Any = "active") -> AccountSummary:
    return AccountSummary(user_id, role, status, None, None, None, None, 1)


def _use_case(
    people: Mapping[UUID, tuple[str, str]], states: Mapping[UUID, str]
) -> ListAssignableStaffUseCase:
    accounts = _Accounts({i: _summary(i, role) for i, (_, role) in people.items()})
    return ListAssignableStaffUseCase(
        accounts,  # type: ignore[arg-type]
        _Credentials(states),  # type: ignore[arg-type]
        _People({i: name for i, (name, _) in people.items()}),  # type: ignore[arg-type]
    )


def test_lists_assignable_staff_sorted_by_display_name() -> None:
    zed, anna, boris = uuid4(), uuid4(), uuid4()
    use_case = _use_case(
        {zed: ("Zed", "admin"), anna: ("anna", "super_admin"), boris: ("Boris", "moderator")},
        {zed: "active", anna: "active", boris: "invited"},
    )

    result = asyncio.run(use_case.execute())

    assert [(item.staff_id, item.display_name, item.role) for item in result] == [
        (anna, "anna", "super_admin"),
        (boris, "Boris", "moderator"),
        (zed, "Zed", "admin"),
    ]


def test_leaves_out_disabled_and_support_accounts() -> None:
    enabled, disabled, support = uuid4(), uuid4(), uuid4()
    use_case = _use_case(
        {enabled: ("Eve", "moderator"), disabled: ("Dan", "admin"), support: ("Sue", "support")},
        {enabled: "active", disabled: "disabled", support: "active"},
    )

    result = asyncio.run(use_case.execute())

    assert [item.staff_id for item in result] == [enabled]


def test_an_empty_staff_gives_an_empty_list() -> None:
    assert asyncio.run(_use_case({}, {}).execute()) == ()


@pytest.mark.parametrize(
    ("role", "status", "state", "expected"),
    [
        ("moderator", "active", "active", True),
        ("admin", "active", None, True),
        ("super_admin", "active", "locked", True),
        ("support", "active", "active", False),
        ("user", "active", None, False),
        ("moderator", "suspended", "active", False),
        ("moderator", "active", "disabled", False),
    ],
)
def test_the_assignee_rule(role: str, status: str, state: str | None, expected: bool) -> None:
    assert is_assignable(role, status, state) is expected
