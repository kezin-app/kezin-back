"""users `AccountReader` over the `users` table (`_ports.md`; AD-10; BRQ-01 A19).

The status is the stored derived column: an expired suspension stays `suspended` until reports
releases its hold (AD-17).
"""

from collections.abc import Collection, Mapping, Sequence
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import Row, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import (
    AccountSummary,
    NotificationProfile,
    StaffRole,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    UserRole,
    UserStatus,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserModel,
)

Language = Literal["ru", "kk", "en"]

# The action id of the hold that decides a suspension or a ban, in the order of
# `derive_account_status`: a running hold first, then the newest one. Null for any other status.
_APPEAL_DECISION_ID = (
    select(
        case(
            (
                UserAccountHoldModel.source == AccountHoldSource.REPORTS_ACTION.value,
                UserAccountHoldModel.source_ref,
            )
        )
    )
    .where(
        UserAccountHoldModel.user_id == UserModel.id,
        UserAccountHoldModel.released_at.is_(None),
        UserAccountHoldModel.kind
        == case(
            (UserModel.status == UserStatus.SUSPENDED.value, AccountHoldKind.SUSPENSION.value),
            (UserModel.status == UserStatus.BANNED.value, AccountHoldKind.BAN.value),
        ),
    )
    .order_by(
        or_(
            UserAccountHoldModel.ends_at.is_(None), UserAccountHoldModel.ends_at > func.now()
        ).desc(),
        UserAccountHoldModel.created_at.desc(),
    )
    .limit(1)
    .scalar_subquery()
)
_SUMMARY_COLUMNS = (
    UserModel.id,
    UserModel.role,
    UserModel.status,
    UserModel.status_until,
    UserModel.status_reason_code,
    _APPEAL_DECISION_ID.label("appeal_decision_id"),
    UserModel.deletion_due_on,
    UserModel.authorization_version,
)
_NON_PERSONALIZED_FEED = "non_personalized"


def _summary(row: Row) -> AccountSummary:
    return AccountSummary(
        user_id=row.id,
        role=UserRole(row.role).value,
        status=UserStatus(row.status).value,
        status_until=row.status_until,
        status_reason_code=row.status_reason_code,
        appeal_decision_id=row.appeal_decision_id,
        deletion_due_on=row.deletion_due_on,
        authorization_version=row.authorization_version,
    )


class UsersAccountReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        return (await self.get_account_summaries([user_id])).get(user_id)

    async def get_account_summaries(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, AccountSummary]:
        if not user_ids:
            return {}
        rows = await self._session.execute(
            select(*_SUMMARY_COLUMNS).where(UserModel.id.in_(set(user_ids)))
        )
        return {row.id: _summary(row) for row in rows}

    async def get_languages(self, user_ids: Collection[UUID]) -> Mapping[UUID, Language]:
        if not user_ids:
            return {}
        rows = await self._session.execute(
            select(UserModel.id, UserModel.effective_language).where(
                UserModel.id.in_(set(user_ids))
            )
        )
        return {row.id: cast(Language, row.effective_language) for row in rows}

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        if not user_ids:
            return {}
        rows = await self._session.execute(
            select(
                UserModel.id,
                UserModel.status,
                UserModel.effective_language,
                UserModel.city_id,
                UserModel.interest_ids,
                UserModel.feed_mode,
            ).where(UserModel.id.in_(set(user_ids)))
        )
        return {
            row.id: NotificationProfile(
                user_id=row.id,
                status=UserStatus(row.status).value,
                language=cast(Language, row.effective_language),
                city_id=row.city_id,
                category_ids=tuple(row.interest_ids),
                non_personalized_feed=row.feed_mode == _NON_PERSONALIZED_FEED,
            )
            for row in rows
        }

    async def list_active_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(UserModel.id)
            .where(
                UserModel.role == UserRole.USER.value,
                UserModel.status == UserStatus.ACTIVE.value,
            )
            .order_by(UserModel.id)
            .offset(offset)
            .limit(limit)
        )
        return list(rows.scalars())

    async def list_staff_user_ids(self, roles: Collection[StaffRole]) -> Sequence[UUID]:
        if not roles:
            return []
        rows = await self._session.execute(
            select(UserModel.id)
            .where(
                UserModel.role.in_(set(roles)),
                UserModel.status == UserStatus.ACTIVE.value,
            )
            .order_by(UserModel.id)
        )
        return list(rows.scalars())

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        if not user_ids:
            return frozenset()
        rows = await self._session.execute(
            select(UserModel.id).where(
                UserModel.id.in_(set(user_ids)), UserModel.status == UserStatus.DELETED.value
            )
        )
        return frozenset(rows.scalars())
