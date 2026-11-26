from uuid import uuid4

import pytest

from app.modules.users.application.mappers.account_summary_mapper import (
    ROLE_FROM_TEMPLATE,
    STATUS_FROM_TEMPLATE,
    account_summary_from_template,
)
from app.modules.users.domain.enums import UserRole, UserStatus


@pytest.mark.parametrize(
    ("template_status", "status"),
    [
        ("active", "active"),
        ("blocked", "banned"),
        ("deletion_requested", "deletion_requested"),
        ("deleted", "deleted"),
    ],
)
def test_account_summary_maps_the_template_status(template_status: str, status: str) -> None:
    user_id = uuid4()

    summary = account_summary_from_template(user_id, "user", template_status, 7)

    assert summary.user_id == user_id
    assert summary.status == status
    assert summary.authorization_version == 7


@pytest.mark.parametrize("role", ["user", "admin", "super_admin"])
def test_account_summary_keeps_the_template_role(role: str) -> None:
    assert account_summary_from_template(uuid4(), role, "active", 1).role == role


def test_account_summary_has_no_hold_details_before_the_users_epic() -> None:
    summary = account_summary_from_template(uuid4(), "user", "blocked", 1)

    assert summary.status_until is None
    assert summary.status_reason_code is None
    assert summary.status_case_id is None
    assert summary.deletion_due_on is None


def test_template_maps_cover_every_template_role_and_status() -> None:
    assert set(ROLE_FROM_TEMPLATE) == {role.value for role in UserRole}
    assert set(STATUS_FROM_TEMPLATE) == {status.value for status in UserStatus}
