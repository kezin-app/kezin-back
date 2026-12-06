"""The staff account use cases without infrastructure (admin foundation story 13-10)."""

import asyncio
from datetime import timedelta
from typing import Any, cast
from uuid import uuid4

import pytest

from app.common.admin.setup_link import AdminAppBaseUrlMissingError, SetupLinkBuilder
from app.common.authorization.enums import StaffRole
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.application.use_cases.change_staff_role import ChangeStaffRoleUseCase
from app.modules.users.application.use_cases.create_staff_account import CreateStaffAccountUseCase
from app.modules.users.application.use_cases.disable_staff_account import (
    DisableStaffAccountUseCase,
)
from app.modules.users.application.use_cases.enable_staff_account import EnableStaffAccountUseCase
from app.modules.users.application.use_cases.list_staff_accounts import ListStaffAccountsUseCase
from app.modules.users.application.use_cases.reissue_staff_setup_link import (
    ReissueStaffSetupLinkUseCase,
)
from app.modules.users.application.use_cases.revoke_staff_sessions import (
    RevokeStaffSessionsUseCase,
)
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import (
    AdminStaffEmailTakenError,
    AdminStaffEmergencyRoleInvalidError,
    AdminStaffLastSuperAdminError,
    AdminStaffNotFoundError,
    AdminStaffSelfChangeForbiddenError,
)
from tests.access_state import AccessStateStoreSpy
from tests.users.admin_fakes import (
    DB_SESSION,
    NOW,
    AuditSpy,
    StaffAccountRepositoryFake,
    StaffCredentialsFake,
    audit_context,
    make_staff_row,
    principal,
)
from tests.users.fakes import SessionWithInfo, UnitOfWorkSpy

LINKS = SetupLinkBuilder("https://admin.example.test")


class Rig:
    def __init__(self) -> None:
        self.accounts = StaffAccountRepositoryFake()
        self.credentials = StaffCredentialsFake()
        self.audit = AuditSpy()
        self.unit = UnitOfWorkSpy()
        self.access_state = AccessStateStoreSpy()
        self.session = SessionWithInfo()
        self.actor = principal(StaffRole.SUPER_ADMIN)
        self.actor_row = self.staff(UserRole.SUPER_ADMIN, user_id=self.actor.user_id)

    def staff(self, role: UserRole, **values: Any) -> Any:
        row = self.accounts.add(make_staff_row(role, **values))
        self.credentials.add(row.user_id)
        return row

    def run(self, coroutine: Any) -> Any:
        return asyncio.run(coroutine)

    def change_role(self) -> ChangeStaffRoleUseCase:
        return ChangeStaffRoleUseCase(
            cast(Any, self.accounts),
            cast(Any, self.credentials),
            self.access_state,
            audit_context(self.audit),
            cast(Any, self.session),
            cast(Any, self.unit),
            clock=lambda: NOW,
        )

    def disable(self) -> DisableStaffAccountUseCase:
        return DisableStaffAccountUseCase(
            cast(Any, self.accounts),
            cast(Any, self.credentials),
            cast(Any, self.credentials),
            audit_context(self.audit),
            DB_SESSION,
            cast(Any, self.unit),
        )


def test_the_list_pages_and_sorts_by_each_key_with_the_unsigned_last() -> None:
    rig = Rig()
    first = rig.staff(UserRole.SUPPORT, created_at=NOW - timedelta(days=3))
    second = rig.staff(UserRole.ADMIN, created_at=NOW - timedelta(days=2))
    rig.credentials.add(first.user_id, last_sign_in_at=NOW - timedelta(hours=5))
    rig.credentials.add(second.user_id, last_sign_in_at=NOW - timedelta(hours=1))
    use_case = ListStaffAccountsUseCase(cast(Any, rig.accounts), cast(Any, rig.credentials))

    def ids(key: str, method: SortingMethod, *, offset: int = 0, limit: int = 20) -> list[Any]:
        page = rig.run(
            use_case.execute(offset=offset, limit=limit, sort_key=key, sorting_method=method)
        )
        return [item.user_id for item in page.items]

    # `rig.actor_row` was created now and has never signed in.
    assert ids("created_at", SortingMethod.ASC)[:2] == [first.user_id, second.user_id]
    assert ids("last_sign_in_at", SortingMethod.DESC) == [
        second.user_id,
        first.user_id,
        rig.actor.user_id,
    ]
    assert ids("last_sign_in_at", SortingMethod.ASC) == [
        first.user_id,
        second.user_id,
        rig.actor.user_id,
    ]
    assert ids("role", SortingMethod.ASC)[0] == second.user_id
    assert ids("created_at", SortingMethod.DESC, offset=1, limit=1) == [second.user_id]


def test_the_list_refuses_another_sort_key_and_skips_rows_without_credentials() -> None:
    rig = Rig()
    rig.accounts.add(make_staff_row(UserRole.SUPPORT))
    use_case = ListStaffAccountsUseCase(cast(Any, rig.accounts), cast(Any, rig.credentials))

    page = rig.run(
        use_case.execute(
            offset=0, limit=20, sort_key="created_at", sorting_method=SortingMethod.ASC
        )
    )
    with pytest.raises(InvalidSortKeyError):
        rig.run(
            use_case.execute(offset=0, limit=20, sort_key="email", sorting_method=SortingMethod.ASC)
        )

    assert page.total_items == 1


def _create(
    rig: Rig,
    *,
    role: UserRole = UserRole.MODERATOR,
    is_emergency: bool = False,
    links: SetupLinkBuilder = LINKS,
) -> Any:
    use_case = CreateStaffAccountUseCase(
        cast(Any, rig.accounts),
        cast(Any, rig.credentials),
        links,
        audit_context(rig.audit),
        DB_SESSION,
        cast(Any, rig.unit),
        clock=lambda: NOW,
    )
    return rig.run(
        use_case.execute(
            rig.actor,
            email=" New.Staff@Example.com ",
            display_name="Mira",
            role=role,
            is_emergency=is_emergency,
        )
    )


def test_creating_an_account_returns_it_invited_with_the_one_time_link() -> None:
    rig = Rig()

    created = _create(rig)

    assert created.account.account_state == "invited"
    assert created.account.email == "new.staff@example.com"
    assert (
        created.setup.setup_url
        == "https://admin.example.test/#/sign-in/password-setup?token=synthetic-token"
    )
    [entry] = rig.audit.actions
    assert entry.action == "users.staff_account.created"
    assert "synthetic-token" not in repr(entry) and "example.com" not in repr(entry.details)
    assert (rig.unit.commits, rig.unit.rollbacks) == (1, 0)


def test_the_emergency_flag_needs_the_super_admin_role_and_writes_nothing_otherwise() -> None:
    rig = Rig()

    with pytest.raises(AdminStaffEmergencyRoleInvalidError):
        _create(rig, role=UserRole.ADMIN, is_emergency=True)

    assert rig.accounts.inserted == []


def test_a_used_email_rolls_the_account_back() -> None:
    rig = Rig()
    rig.credentials.email_taken = True

    with pytest.raises(AdminStaffEmailTakenError):
        _create(rig)

    assert (rig.unit.commits, rig.unit.rollbacks) == (0, 1)
    assert rig.audit.actions == []


def test_a_missing_link_base_writes_nothing() -> None:
    rig = Rig()

    with pytest.raises(AdminAppBaseUrlMissingError):
        _create(rig, links=SetupLinkBuilder(None))

    assert rig.accounts.inserted == []


def test_a_role_change_bumps_the_version_after_the_commit_and_audits_the_reason() -> None:
    rig = Rig()
    target = rig.staff(UserRole.SUPPORT)

    account = rig.run(
        rig.change_role().execute(
            rig.actor, target.user_id, UserRole.MODERATOR, "Promoted for cases"
        )
    )

    assert account.role is UserRole.MODERATOR
    assert rig.accounts.role_writes == [(target.user_id, UserRole.MODERATOR, NOW)]
    [entry] = rig.audit.actions
    assert (entry.action, entry.reason, entry.details) == (
        "users.staff_account.role_changed",
        "Promoted for cases",
        {"from": "support", "to": "moderator"},
    )
    assert (rig.unit.commits, rig.unit.rollbacks) == (1, 0)
    # The new version reaches Redis only after the commit: it is a registered callback.
    assert len(rig.session.info["after_commit_callbacks"]) == 1
    assert rig.access_state.versions == []


def test_a_request_for_the_current_role_changes_nothing() -> None:
    rig = Rig()
    target = rig.staff(UserRole.SUPPORT)

    rig.run(rig.change_role().execute(rig.actor, target.user_id, UserRole.SUPPORT, "No change"))

    assert (rig.accounts.role_writes, rig.audit.actions) == ([], [])


def test_nobody_changes_their_own_role_or_account() -> None:
    rig = Rig()

    with pytest.raises(AdminStaffSelfChangeForbiddenError):
        rig.run(
            rig.change_role().execute(rig.actor, rig.actor.user_id, UserRole.ADMIN, "Step down")
        )
    with pytest.raises(AdminStaffSelfChangeForbiddenError):
        rig.run(rig.disable().execute(rig.actor, rig.actor.user_id, "Leave"))

    assert rig.accounts.role_writes == []


def test_the_last_active_super_admin_cannot_be_demoted_or_disabled() -> None:
    rig = Rig()
    only = rig.staff(UserRole.SUPER_ADMIN)
    rig.credentials.add(rig.actor_row.user_id, state="disabled")  # the caller no longer counts

    with pytest.raises(AdminStaffLastSuperAdminError):
        rig.run(rig.change_role().execute(rig.actor, only.user_id, UserRole.ADMIN, "Demote"))
    with pytest.raises(AdminStaffLastSuperAdminError):
        rig.run(rig.disable().execute(rig.actor, only.user_id, "Disable"))

    assert (rig.accounts.role_writes, rig.credentials.calls) == ([], [])


def test_another_active_super_admin_lets_a_super_admin_be_changed() -> None:
    rig = Rig()
    other = rig.staff(UserRole.SUPER_ADMIN)

    account = rig.run(rig.change_role().execute(rig.actor, other.user_id, UserRole.ADMIN, "Demote"))

    assert account.role is UserRole.ADMIN


def test_disable_and_enable_move_the_account_state() -> None:
    rig = Rig()
    target = rig.staff(UserRole.MODERATOR)
    enable = EnableStaffAccountUseCase(
        cast(Any, rig.accounts),
        cast(Any, rig.credentials),
        cast(Any, rig.credentials),
        audit_context(rig.audit),
        DB_SESSION,
        cast(Any, rig.unit),
    )

    disabled = rig.run(rig.disable().execute(rig.actor, target.user_id, "Left the team"))
    enabled = rig.run(enable.execute(rig.actor, target.user_id, "Back on the team"))

    assert (disabled.account_state, enabled.account_state) == ("disabled", "active")
    assert [entry.action for entry in rig.audit.actions] == [
        "users.staff_account.disabled",
        "users.staff_account.enabled",
    ]


@pytest.mark.parametrize("known_as", ["app_user", "unknown"])
def test_an_id_that_is_not_a_staff_row_is_not_found_by_every_operation(known_as: str) -> None:
    rig = Rig()
    user_id = uuid4()
    if known_as == "app_user":
        rig.accounts.add(make_staff_row(UserRole.USER, user_id=user_id))
    reissue = ReissueStaffSetupLinkUseCase(
        cast(Any, rig.accounts),
        cast(Any, rig.credentials),
        LINKS,
        audit_context(rig.audit),
        DB_SESSION,
        cast(Any, rig.unit),
    )
    revoke = RevokeStaffSessionsUseCase(
        cast(Any, rig.accounts),
        cast(Any, rig.credentials),
        audit_context(rig.audit),
        DB_SESSION,
        cast(Any, rig.unit),
    )

    for call in (
        rig.change_role().execute(rig.actor, user_id, UserRole.ADMIN, "Reason"),
        rig.disable().execute(rig.actor, user_id, "Reason"),
        reissue.execute(rig.actor, user_id, "Reason"),
        revoke.execute(rig.actor, user_id, "Reason"),
    ):
        with pytest.raises(AdminStaffNotFoundError):
            rig.run(call)
    assert rig.audit.actions == []


def test_reissue_returns_the_link_once_and_revoke_the_count_both_audited_with_the_reason() -> None:
    rig = Rig()
    target = rig.staff(UserRole.MODERATOR)
    reissue = ReissueStaffSetupLinkUseCase(
        cast(Any, rig.accounts),
        cast(Any, rig.credentials),
        LINKS,
        audit_context(rig.audit),
        DB_SESSION,
        cast(Any, rig.unit),
    )
    revoke = RevokeStaffSessionsUseCase(
        cast(Any, rig.accounts),
        cast(Any, rig.credentials),
        audit_context(rig.audit),
        DB_SESSION,
        cast(Any, rig.unit),
    )

    link = rig.run(reissue.execute(rig.actor, target.user_id, "Forgot the password"))
    count = rig.run(revoke.execute(rig.actor, target.user_id, "Lost laptop"))

    assert link.setup_url.endswith("?token=synthetic-new-token")
    assert count == 3
    assert [(e.action, e.reason) for e in rig.audit.actions] == [
        ("users.staff_account.setup_link_reissued", "Forgot the password"),
        ("users.staff_account.sessions_revoked", "Lost laptop"),
    ]
    assert "synthetic-new-token" not in repr(rig.audit.actions)
