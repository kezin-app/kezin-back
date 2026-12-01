from app.common.clock import Clock, utc_now
from app.modules.audits.domain.interfaces.repositories import AuditAccessRepository
from app.modules.audits.domain.rules.retention import almaty_day


class PurgeAccessLogUseCase:
    """`audits.purge_access_log`: deletes access entries whose `purge_after` is before today
    (Almaty), the only delete the database lets through (BRQ-13 R7). Action entries are never
    touched: the repository only knows the access table. Safe to run twice."""

    def __init__(self, repository: AuditAccessRepository, *, clock: Clock = utc_now) -> None:
        self._repository = repository
        self._clock = clock

    async def execute(self) -> int:
        return await self._repository.purge_expired(almaty_day(self._clock()))
