from datetime import datetime

from app.modules.users.application.dto import DataExportDto
from app.modules.users.domain.entities import DataExport
from app.modules.users.domain.rules.data_export import current_status, next_request_available_at


def data_export_dto(export: DataExport, now: datetime) -> DataExportDto:
    """The export as its owner sees it at `now`: `expired` once the link has ended, and the
    next request possible 24 hours after this one."""
    return DataExportDto(
        export_id=export.id,
        status=current_status(export, now),
        requested_at=export.requested_at,
        due_on=export.due_on,
        ready_at=export.ready_at,
        link_expires_at=export.link_expires_at,
        next_request_available_at=next_request_available_at(export.requested_at),
    )
