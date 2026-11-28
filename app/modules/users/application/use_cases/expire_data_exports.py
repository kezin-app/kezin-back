import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.users.domain.entities import DataExport, DataExportsExpiry
from app.modules.users.domain.enums import DataExportStatus
from app.modules.users.domain.events import export_expired_event
from app.modules.users.domain.interfaces.integrations import DataExportStorage
from app.modules.users.domain.interfaces.repositories import DataExportRepository, UnitOfWork

logger = logging.getLogger(__name__)

EXPIRY_BATCH_SIZE: Final = 100


class ExpireDataExportsUseCase:
    """`users.expire_data_exports` (users.md §2.8, §7; BRQ-02 S6.3, A12), hourly.

    The job's own session only lists the `ready` exports whose link has ended, in batches; its
    transaction ends after every listing. Every export is then expired in a session of its own:
    it is locked again and checked, its file is deleted from the store (a file already gone is
    not an error), it becomes `expired` with `object_key` cleared, and `users.export.expired` is
    emitted. A failing export is rolled back, logged at ERROR as `data_export_expiry_failed` and
    left `ready` for the next run; the others are still processed. The run summary is logged at
    WARNING when an export failed.
    """

    def __init__(
        self,
        exports: DataExportRepository,
        listing: UnitOfWork,
        new_session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        storage: DataExportStorage,
        *,
        exports_for: Callable[[AsyncSession], DataExportRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
        clock: Clock = utc_now,
        batch_size: int = EXPIRY_BATCH_SIZE,
    ) -> None:
        self._exports = exports
        self._listing = listing
        self._new_session = new_session
        self._storage = storage
        self._exports_for = exports_for
        self._outbox_for = outbox_for
        self._unit_of_work_for = unit_of_work_for
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self) -> DataExportsExpiry:
        now = self._clock()
        expired = failed = 0
        last: DataExport | None = None
        while True:
            batch = await self._exports.lock_link_expired(now, limit=self._batch_size, after=last)
            # The listing transaction ends here: an export is expired on a connection of its own.
            await self._listing.rollback()
            for listed in batch:
                try:
                    expired += await self._expire(listed.id, now)
                except Exception as error:
                    failed += 1
                    logger.error(
                        "data_export_expiry_failed export_id=%s user_id=%s error=%s",
                        listed.id,
                        listed.user_id,
                        type(error).__name__,
                        exc_info=True,
                    )
            if len(batch) < self._batch_size:
                break
            last = batch[-1]
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "users_data_exports_expired expired=%s failed=%s",
            expired,
            failed,
        )
        return DataExportsExpiry(expired=expired, failed=failed)

    async def _expire(self, export_id: UUID, now: datetime) -> int:
        async with self._new_session() as session:
            unit_of_work = self._unit_of_work_for(session)
            try:
                done = await self._expire_in(session, export_id, now)
                await unit_of_work.commit()
            except BaseException:
                await unit_of_work.rollback()
                raise
        return done

    async def _expire_in(self, session: AsyncSession, export_id: UUID, now: datetime) -> int:
        exports = self._exports_for(session)
        export = await exports.lock(export_id)
        # Another run may have expired it since it was listed.
        if (
            export is None
            or export.status is not DataExportStatus.READY
            or export.link_expires_at is None
            or export.link_expires_at > now
        ):
            return 0
        if export.object_key is not None:
            await self._storage.delete_object(export.object_key)
        await exports.mark_expired(export.id)
        await self._outbox_for(session).emit(export_expired_event(export, at=now))
        return 1
