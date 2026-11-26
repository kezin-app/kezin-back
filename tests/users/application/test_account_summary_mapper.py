from uuid import uuid4

import pytest

from app.modules.users.application.mappers.account_summary_mapper import (
    ROLE_FROM_TEMPLATE,
    STATUS_FROM_TEMPLATE,
    account_summary_from_template,
)
from app.modules.users.domain.enums import UserRole, UserStatus


@pytest.mark.parametrize(
    "status", ["active", "suspended", "banned", "deletion_requested", "deleted"]
)
def test_account_summary_keeps_every_contract_status(status: str) -> None:
    user_id = uuid4()

    summary = account_summary_from_template(user_id, "user", status, 7)

    assert summary.user_id == user_id
    assert summary.status == status
    assert summary.authorization_version == 7


@pytest.mark.parametrize("role", ["user", "support", "moderator", "admin", "super_admin"])
def test_account_summary_keeps_every_contract_role(role: str) -> None:
    assert account_summary_from_template(uuid4(), role, "active", 1).role == role


def test_account_summary_has_no_hold_details_before_the_users_epic() -> None:
    summary = account_summary_from_template(uuid4(), "user", "banned", 1)

    assert summary.status_until is None
    assert summary.status_reason_code is None
    assert summary.status_case_id is None
    assert summary.deletion_due_on is None


def test_maps_cover_every_role_and_status() -> None:
    assert set(ROLE_FROM_TEMPLATE) == {role.value for role in UserRole}
    assert set(STATUS_FROM_TEMPLATE) == {status.value for status in UserStatus}


def test_the_retired_template_status_blocked_is_not_mapped() -> None:
    with pytest.raises(KeyError):
        account_summary_from_template(uuid4(), "user", "blocked", 1)
