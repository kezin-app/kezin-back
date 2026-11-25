"""Auth implementation of the `ActiveUserCountReader` port (`app/common/contracts/active_users.py`).

Counts only, over `auth_user_activity_days`; no user id leaves this reader (BRQ-13 R14).

Rows are kept for 35 days (auth.md §2.4). A day, or a month whose first day, is before the
oldest kept day (today in Asia/Almaty minus 35 days) may be partly purged, so it raises
`ValueError` instead of returning a low count; the consumer counts each day within the window.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.active_users import ActiveUserCountReader, KzActiveUserCount
from app.modules.auth.domain.activity_days import (
    ACTIVE_USER_COUNT_METHOD_VERSION,
    activity_day,
    month_days,
    oldest_kept_activity_day,
)
from app.modules.auth.infrastructure.sqlalchemy_models import UserActivityDayModel


class AuthActiveUserCountReader(ActiveUserCountReader):
    def __init__(
        self, session: AsyncSession, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._session = session
        self._clock = clock

    def _require_kept(self, day: date) -> None:
        oldest_kept = oldest_kept_activity_day(activity_day(self._clock()))
        if day < oldest_kept:
            raise ValueError(
                f"{day.isoformat()} is outside the 35-day activity window "
                f"(oldest kept day {oldest_kept.isoformat()}); its rows may be purged"
            )

    async def count_kz_active_users(self, day: date) -> KzActiveUserCount:
        self._require_kept(day)
        result = await self._session.execute(
            select(func.count())
            .select_from(UserActivityDayModel)
            .where(UserActivityDayModel.day == day, UserActivityDayModel.is_kz.is_(True))
        )
        return KzActiveUserCount(
            count=int(result.scalar_one()), method_version=ACTIVE_USER_COUNT_METHOD_VERSION
        )

    async def count_kz_active_users_in_month(self, month: str) -> int:
        first_day, last_day = month_days(month)
        self._require_kept(first_day)
        result = await self._session.execute(
            select(func.count(distinct(UserActivityDayModel.user_id))).where(
                UserActivityDayModel.day.between(first_day, last_day),
                UserActivityDayModel.is_kz.is_(True),
            )
        )
        return int(result.scalar_one())
