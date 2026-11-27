"""Who sees a public profile (BRQ-02 A1, A2, A13, R1; users.yaml `users_get_public_profile`).

The order is fixed: a deleted or deletion-pending account is gone (`USER_DELETED`) before any
other answer; a staff or banned account is not available (`PROFILE_NOT_AVAILABLE`). A suspended
account stays visible. Whether the owner blocked the viewer is read through the blocks port and
decided after this rule.
"""

from enum import StrEnum
from typing import Final

from app.modules.users.domain.enums import UserRole, UserStatus

DELETED_STATUSES: Final = frozenset({UserStatus.DELETION_REQUESTED, UserStatus.DELETED})


class ProfileVisibility(StrEnum):
    VISIBLE = "visible"
    DELETED = "deleted"
    NOT_AVAILABLE = "not_available"


def public_profile_visibility(role: UserRole, status: UserStatus) -> ProfileVisibility:
    if status in DELETED_STATUSES:
        return ProfileVisibility.DELETED
    if role is not UserRole.USER or status is UserStatus.BANNED:
        return ProfileVisibility.NOT_AVAILABLE
    return ProfileVisibility.VISIBLE
