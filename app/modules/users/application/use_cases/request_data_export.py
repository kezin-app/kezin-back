import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import RequestedDataExportDto
from app.modules.users.application.mappers.data_export_mapper import data_export_dto
from app.modules.users.domain.entities import NewDataExport
from app.modules.users.domain.enums import DataExportSource
from app.modules.users.domain.events import export_requested_event
from app.modules.users.domain.interfaces.repositories import DataExportRepository, UnitOfWork
from app.modules.users.domain.rules.age import almaty_date
from app.modules.users.domain.rules.data_export import (
    BUILD_DATA_EXPORT_JOB_NAME,
    EXPORT_DUE_WORKING_DAYS,
    FIRST_BUILD_LOCK_VERSION,
    blocks_new_request,
    build_queueing_lock,
)

logger = logging.getLogger(__name__)


class RequestDataExportUseCase:
    """`users_request_data_export` (users.yaml; users.md §2.8; BRQ-02 S6.1-S6.2, A10, A12, R8,
    AC10; Q-USERS-8).

    One transaction: it takes the lock of the user's exports and reads the latest one. An export
    requested less than 24 hours ago is returned as it is, whatever its status, and nothing is
    written (the calendar is not asked). Otherwise it computes the due date (15 working days
    after the same `now`, as an Asia/Almaty date), inserts a `preparing` row (source `user`),
    requests
    `users.build_data_export` through the outbox, emits `users.export.requested` with
    `request_id = export_id`, and commits. Any failure rolls everything back. Allowed in a
    restricted session.
    """

    def __init__(
        self,
        exports: DataExportRepository,
        working_days: WorkingDayCalendarReader,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._exports = exports
        self._working_days = working_days
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID) -> RequestedDataExportDto:
        try:
            await self._exports.lock_user_exports(user_id)
            now = self._clock()
            latest = await self._exports.get_latest(user_id)
            if latest is not None and blocks_new_request(latest, now):
                await self._unit_of_work.rollback()
                return RequestedDataExportDto(export=data_export_dto(latest, now), is_new=False)
            due_on = almaty_date(
                await self._working_days.add_working_days(now, EXPORT_DUE_WORKING_DAYS)
            )
            export = await self._exports.insert(
                user_id,
                NewDataExport(source=DataExportSource.USER, requested_at=now, due_on=due_on),
            )
            await self._outbox.request_job(
                JobRequest(
                    job_name=BUILD_DATA_EXPORT_JOB_NAME,
                    args={"export_id": export.id},
                    queueing_lock=build_queueing_lock(export.id, FIRST_BUILD_LOCK_VERSION),
                )
            )
            await self._outbox.emit(export_requested_event(export))
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        logger.info("data_export_requested user_id=%s export_id=%s", user_id, export.id)
        return RequestedDataExportDto(export=data_export_dto(export, now), is_new=True)
