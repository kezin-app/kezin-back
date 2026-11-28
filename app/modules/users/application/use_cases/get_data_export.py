from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.users.application.dto import DataExportDto
from app.modules.users.application.mappers.data_export_mapper import data_export_dto
from app.modules.users.domain.exceptions import DataExportNotFoundError
from app.modules.users.domain.interfaces.repositories import DataExportRepository


class GetDataExportUseCase:
    """`users_get_data_export` (users.yaml; BRQ-02 S6.2-S6.3, 4.6): the status of one of the
    caller's exports. An unknown id and another user's export are the same 404
    `DATA_EXPORT_NOT_FOUND`. Allowed in a restricted session."""

    def __init__(self, exports: DataExportRepository, *, clock: Clock = utc_now) -> None:
        self._exports = exports
        self._clock = clock

    async def execute(self, user_id: UUID, export_id: UUID) -> DataExportDto:
        export = await self._exports.get(export_id)
        if export is None or export.user_id != user_id:
            raise DataExportNotFoundError()
        return data_export_dto(export, self._clock())
