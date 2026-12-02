from uuid import uuid4

import pytest

from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.exceptions import AdminStaffEmergencyRoleInvalidError
from app.modules.users.domain.rules.staff_accounts import (
    ensure_emergency_role,
    other_active_super_admins,
)
from tests.users.admin_fakes import make_staff_row


def test_only_a_super_admin_can_be_the_emergency_account() -> None:
    ensure_emergency_role(UserRole.SUPER_ADMIN, True)
    ensure_emergency_role(UserRole.ADMIN, False)

    with pytest.raises(AdminStaffEmergencyRoleInvalidError):
        ensure_emergency_role(UserRole.ADMIN, True)


def test_other_active_super_admins_count_only_those_who_can_sign_in() -> None:
    target = make_staff_row(UserRole.SUPER_ADMIN)
    active = make_staff_row(UserRole.SUPER_ADMIN)
    locked = make_staff_row(UserRole.SUPER_ADMIN)
    invited = make_staff_row(UserRole.SUPER_ADMIN)
    disabled = make_staff_row(UserRole.SUPER_ADMIN)
    suspended = make_staff_row(UserRole.SUPER_ADMIN, status=UserStatus.SUSPENDED)
    admin = make_staff_row(UserRole.ADMIN)
    states = {
        target.user_id: "active",
        active.user_id: "active",
        locked.user_id: "locked",
        invited.user_id: "invited",
        disabled.user_id: "disabled",
        suspended.user_id: "active",
        admin.user_id: "active",
    }

    count = other_active_super_admins(
        [target, active, locked, invited, disabled, suspended, admin],
        states,
        excluding=target.user_id,
    )

    assert count == 2


def test_a_super_admin_without_credentials_does_not_count() -> None:
    target, other = make_staff_row(UserRole.SUPER_ADMIN), make_staff_row(UserRole.SUPER_ADMIN)

    assert other_active_super_admins([target, other], {}, excluding=target.user_id) == 0
    assert other_active_super_admins([target], {target.user_id: "active"}, excluding=uuid4()) == 1
