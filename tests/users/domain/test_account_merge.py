from uuid import uuid4

import pytest

from app.modules.users.domain.entities import DerivedAccountStatus, LockedAccount
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.rules.account_merge import may_close_provisional_account


def _account(status: UserStatus, role: UserRole = UserRole.USER) -> LockedAccount:
    return LockedAccount(
        user_id=uuid4(),
        role=role,
        derived=DerivedAccountStatus(status, None, None, None),
        authorization_version=1,
        deleted_at=None,
    )


@pytest.mark.parametrize(
    "target_status",
    [
        UserStatus.ACTIVE,
        UserStatus.SUSPENDED,
        UserStatus.BANNED,
        UserStatus.DELETION_REQUESTED,
    ],
)
def test_an_active_app_user_may_merge_into_any_target_that_is_not_deleted(
    target_status: UserStatus,
) -> None:
    assert may_close_provisional_account(_account(UserStatus.ACTIVE), _account(target_status))


@pytest.mark.parametrize(
    ("provisional", "target"),
    [
        (_account(UserStatus.SUSPENDED), _account(UserStatus.ACTIVE)),
        (_account(UserStatus.BANNED), _account(UserStatus.ACTIVE)),
        (_account(UserStatus.DELETION_REQUESTED), _account(UserStatus.ACTIVE)),
        (_account(UserStatus.DELETED), _account(UserStatus.ACTIVE)),
        (_account(UserStatus.ACTIVE, UserRole.MODERATOR), _account(UserStatus.ACTIVE)),
        (_account(UserStatus.ACTIVE), _account(UserStatus.DELETED)),
    ],
)
def test_other_merges_are_refused(provisional: LockedAccount, target: LockedAccount) -> None:
    assert not may_close_provisional_account(provisional, target)


def test_an_account_never_merges_into_itself() -> None:
    account = _account(UserStatus.ACTIVE)

    assert not may_close_provisional_account(account, account)
