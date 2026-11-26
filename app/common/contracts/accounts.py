"""Account port. Owner: users. Consumers: auth, blocks, notifications, requests, plans,
invitations, chats.

Until the users epic, users implements it with interim adapters over the template tables.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol
from uuid import UUID

StaffRole = Literal["super_admin", "admin", "moderator", "support"]
AccountRole = Literal["user", "support", "moderator", "admin", "super_admin"]
AccountStatus = Literal["active", "suspended", "banned", "deletion_requested", "deleted"]


@dataclass(frozen=True)
class AccountSummary:
    user_id: UUID
    role: AccountRole
    status: AccountStatus
    status_until: datetime | None
    status_reason_code: str | None
    status_case_id: UUID | None  # decision the user can appeal (ErrorDetails.appeal_case_id)
    deletion_due_on: date | None
    authorization_version: int


@dataclass(frozen=True)
class NotificationProfile:
    user_id: UUID
    status: AccountStatus
    language: Literal["ru", "kk", "en"]
    city_id: UUID | None
    category_ids: tuple[UUID, ...]
    non_personalized_feed: bool


class AccountReader(Protocol):
    """`status` is the derived account status (AD-10: highest-precedence active hold,
    `deleted > deletion_requested > banned > suspended > active`)."""

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None: ...

    async def get_account_summaries(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, AccountSummary]: ...

    async def get_languages(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, Literal["ru", "kk", "en"]]: ...

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]: ...

    async def list_active_user_ids(
        self, offset: int, limit: int
    ) -> Sequence[UUID]: ...  # incident notices to all users

    async def list_staff_user_ids(
        self, roles: Collection[StaffRole]
    ) -> Sequence[UUID]: ...  # staff alert recipients

    async def filter_erased(
        self, user_ids: Collection[UUID]
    ) -> frozenset[UUID]: ...  # erasure tombstone: ids whose status is deleted
