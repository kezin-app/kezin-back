import asyncio
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.modules.users.application.dto import AdminLegalHoldDto
from app.modules.users.application.use_cases.create_legal_hold import CreateLegalHoldUseCase
from app.modules.users.domain.entities import StaffRef
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import UserNotFoundError
from tests.users.admin_fakes import (
    DB_SESSION,
    NOW,
    AdminUserRepositoryFake,
    AuditSpy,
    LegalHoldRepositoryFake,
    audit_context,
    principal,
)
from tests.users.fakes import AccountHoldRepositoryFake, UnitOfWorkSpy


def _create(
    accounts: AccountHoldRepositoryFake,
    user_id: UUID,
    case_id: UUID | None,
    *,
    holds: LegalHoldRepositoryFake | None = None,
    audit: AuditSpy | None = None,
    unit: UnitOfWorkSpy | None = None,
) -> AdminLegalHoldDto:
    staff = principal(StaffRole.MODERATOR)
    users = AdminUserRepositoryFake(
        staff={staff.user_id: StaffRef(staff.user_id, "Mira", UserRole.MODERATOR)}
    )
    use_case = CreateLegalHoldUseCase(
        cast(Any, accounts),
        cast(Any, holds or LegalHoldRepositoryFake()),
        cast(Any, users),
        audit_context(audit or AuditSpy()),
        DB_SESSION,
        cast(Any, unit or UnitOfWorkSpy()),
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute(staff, user_id, "Authority request 17", case_id))


def test_a_hold_with_a_case_is_stored_against_the_case_and_audited() -> None:
    accounts = AccountHoldRepositoryFake()
    user_id = accounts.add_account()
    case_id = uuid4()
    holds, audit, unit = LegalHoldRepositoryFake(), AuditSpy(), UnitOfWorkSpy()

    result = _create(accounts, user_id, case_id, holds=holds, audit=audit, unit=unit)

    [stored] = holds.inserted
    assert (stored.held_module, stored.held_object_type, stored.held_object_ids) == (
        "reports",
        "case",
        (case_id,),
    )
    assert (result.user_id, result.case_id, result.placed_at, result.released_at) == (
        user_id,
        case_id,
        NOW,
        None,
    )
    assert result.placed_by.display_name == "Mira"
    [entry] = audit.actions
    assert (entry.action, entry.object_id, entry.case_id, entry.reason) == (
        "users.legal_hold.placed",
        user_id,
        case_id,
        "Authority request 17",
    )
    assert accounts.locked == [[user_id]]
    assert (unit.commits, unit.rollbacks) == (1, 0)


def test_a_hold_without_a_case_names_the_account() -> None:
    accounts = AccountHoldRepositoryFake()
    user_id = accounts.add_account()
    holds = LegalHoldRepositoryFake()

    _create(accounts, user_id, None, holds=holds)

    [stored] = holds.inserted
    assert (stored.held_module, stored.held_object_type, stored.held_object_ids) == (
        "users",
        "account",
        (),
    )
    assert stored.scope == "Authority request 17"


@pytest.mark.parametrize("role", [UserRole.MODERATOR, None])
def test_only_an_app_account_can_be_held(role: UserRole | None) -> None:
    accounts = AccountHoldRepositoryFake()
    user_id = accounts.add_account(role=role) if role is not None else uuid4()
    unit = UnitOfWorkSpy()

    with pytest.raises(UserNotFoundError):
        _create(accounts, user_id, None, unit=unit)

    assert (unit.commits, unit.rollbacks) == (0, 1)
