import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.users.application.dto import DataExportDownloadDto
from app.modules.users.domain.enums import DataExportStatus
from app.modules.users.domain.exceptions import (
    DataExportExpiredError,
    DataExportFileMissingError,
    DataExportNotFoundError,
    DataExportNotReadyError,
)
from app.modules.users.domain.interfaces.integrations import DataExportLinkSigner
from app.modules.users.domain.interfaces.repositories import DataExportRepository
from app.modules.users.domain.rules.data_export import download_url_seconds, is_link_expired

logger = logging.getLogger(__name__)


class GetDataExportDownloadUseCase:
    """`users_get_data_export_download` (users.yaml; BRQ-02 S6.3, A12, AC14; D-11).

    Only the owner gets an answer: an unknown id and another user's export are 404
    `DATA_EXPORT_NOT_FOUND`. A `preparing` export is 409 `DATA_EXPORT_NOT_READY`; an `expired`
    one, or a `ready` one whose 7-day link has ended, is 410 `DATA_EXPORT_EXPIRED`. Otherwise
    every call signs a fresh GET URL valid 300 seconds (less when the 7-day link ends sooner), so the file is never reachable by a
    long-lived link. Neither the URL nor the file is logged. Allowed in a restricted session.
    """

    def __init__(
        self,
        exports: DataExportRepository,
        links: DataExportLinkSigner,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._exports = exports
        self._links = links
        self._clock = clock

    async def execute(self, user_id: UUID, export_id: UUID) -> DataExportDownloadDto:
        export = await self._exports.get(export_id)
        if export is None or export.user_id != user_id:
            raise DataExportNotFoundError()
        if export.status is DataExportStatus.PREPARING:
            raise DataExportNotReadyError()
        now = self._clock()
        if is_link_expired(export, now):
            raise DataExportExpiredError()
        if export.object_key is None or export.size_bytes is None or export.link_expires_at is None:
            logger.error("data_export_file_missing export_id=%s", export.id)
            raise DataExportFileMissingError()
        url, url_expires_at = await self._links.presign_get(
            export.object_key, expires_in_seconds=download_url_seconds(export.link_expires_at, now)
        )
        return DataExportDownloadDto(
            url=url, url_expires_at=url_expires_at, size_bytes=export.size_bytes
        )
