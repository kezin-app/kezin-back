from app.common.clock import Clock, utc_now
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.rules.activity_days import activity_day, oldest_kept_activity_day


class PurgeActivityDaysUseCase:
    """Job `auth.purge_activity_days` (auth.md §2.4, §7): delete the `auth_user_activity_days`
    rows whose day is more than 35 days before today in Asia/Almaty. Idempotent; runs in the
    worker's transaction, which commits."""

    def __init__(self, auth_repository: AuthRepository, *, clock: Clock = utc_now) -> None:
        self._auth = auth_repository
        self._clock = clock

    async def execute(self) -> int:
        today = activity_day(self._clock())
        return await self._auth.delete_activity_days_before(oldest_kept_activity_day(today))
