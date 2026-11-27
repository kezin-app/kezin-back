import pytest

from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.rules.profile_visibility import (
    ProfileVisibility,
    public_profile_visibility,
)


@pytest.mark.parametrize(
    ("role", "status", "expected"),
    [
        (UserRole.USER, UserStatus.ACTIVE, ProfileVisibility.VISIBLE),
        (UserRole.USER, UserStatus.SUSPENDED, ProfileVisibility.VISIBLE),
        (UserRole.USER, UserStatus.BANNED, ProfileVisibility.NOT_AVAILABLE),
        (UserRole.USER, UserStatus.DELETION_REQUESTED, ProfileVisibility.DELETED),
        (UserRole.USER, UserStatus.DELETED, ProfileVisibility.DELETED),
        (UserRole.MODERATOR, UserStatus.ACTIVE, ProfileVisibility.NOT_AVAILABLE),
        (UserRole.SUPER_ADMIN, UserStatus.ACTIVE, ProfileVisibility.NOT_AVAILABLE),
    ],
)
def test_public_profile_visibility(
    role: UserRole, status: UserStatus, expected: ProfileVisibility
) -> None:
    assert public_profile_visibility(role, status) is expected


def test_a_deleted_staff_account_is_gone_before_it_is_unavailable() -> None:
    assert (
        public_profile_visibility(UserRole.ADMIN, UserStatus.DELETION_REQUESTED)
        is ProfileVisibility.DELETED
    )
