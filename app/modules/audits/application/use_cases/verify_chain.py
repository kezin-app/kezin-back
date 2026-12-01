import logging
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import StaffRole
from app.common.contracts.staff_alerts import StaffAlertService
from app.modules.audits.domain.interfaces.repositories import AuditChainRepository
from app.modules.audits.domain.rules.chain_check import first_broken_entry
from app.modules.audits.domain.rules.retention import almaty_day, almaty_day_bounds

logger = logging.getLogger(__name__)

CHAIN_MISMATCH_ALERT = "audit_chain_mismatch"
CHAIN_MISMATCH_ROLES: tuple[StaffRole, ...] = ("super_admin",)
CHAIN_MISMATCH_OBJECT_TYPE = "audit_entry"
BATCH_SIZE = 500


class VerifyChainUseCase:
    """`audits.verify_chain`: recomputes the hashes of the previous Almaty day's action entries
    and the link of the first one to the entry before it (BRQ-13 R6; D-28).

    On a mismatch it logs ERROR with the entry id (never the row) and sends one staff alert
    to the super admins on the caller's session. Entries are read in `seq` order, in batches.
    The alert is a writing port: a failure propagates, the job's transaction rolls back and the
    run is retried.
    """

    def __init__(
        self,
        repository: AuditChainRepository,
        alerts: StaffAlertService,
        *,
        clock: Clock = utc_now,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        self._repository = repository
        self._alerts = alerts
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self, session: AsyncSession) -> UUID | None:
        """Returns the id of the first broken entry, or none when the day is intact."""
        day = almaty_day(self._clock()) - timedelta(days=1)
        start, end = almaty_day_bounds(day)
        broken = await self._first_broken_entry(start, end)
        if broken is None:
            logger.info("audit_chain_verified day=%s", day.isoformat())
            return None
        logger.error("audit_chain_mismatch day=%s entry_id=%s", day.isoformat(), broken)
        await self._alerts.send(
            session,
            alert_type=CHAIN_MISMATCH_ALERT,
            roles=CHAIN_MISMATCH_ROLES,
            object_type=CHAIN_MISMATCH_OBJECT_TYPE,
            object_id=broken,
            params={},
        )
        return broken

    async def _first_broken_entry(self, start: datetime, end: datetime) -> UUID | None:
        anchor: str | None = None
        after_seq = 0
        first_batch = True
        while True:
            batch = await self._repository.entries_in_window(
                start, end, after_seq=after_seq, limit=self._batch_size
            )
            if not batch:
                return None
            if first_batch:
                previous = await self._repository.entry_before(batch[0].seq)
                anchor = None if previous is None else previous.entry_hash
                first_batch = False
            broken = first_broken_entry(anchor, batch)
            if broken is not None:
                return broken
            anchor = batch[-1].entry_hash
            after_seq = batch[-1].seq
