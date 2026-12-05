"""`PersonalDataExportProvider` of attendances (`attendances.md` §5.1, `_ports.md`; BRQ-02 S6.1,
R8, AC10).

The user's own rows only: their attendance records (active and removed) and the log entries of
changes to those records. Other people never appear: who created a record (`created_by`), who
made a change (`actor_id`), the free-text reason and the reports case are left out; the actor is
given only by its kind. Methods use the API spelling (`check_off`, D-ATT-3). The export job passes
no session, so the provider opens one read session per call and never writes. Bound in
`app/core/dependencies.py` and listed in `EXPECTED_EXPORT_MODULES`.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
    AttendanceRecordModel,
)

_API_METHOD = {AttendanceMethod.CHECKOFF.value: "check_off"}


def _method(stored: str) -> str:
    return _API_METHOD.get(stored, stored)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


class AttendancesPersonalDataExportReader:
    module = "attendances"

    def __init__(self, sessions: Callable[[], AbstractAsyncContextManager[AsyncSession]]) -> None:
        self._sessions = sessions

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        try:
            async with self._sessions() as session:
                section = await self._export(session, user_id)
                await session.rollback()
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError("database") from exc
        return section

    async def _export(self, session: AsyncSession, user_id: UUID) -> Mapping[str, object]:
        records = await session.scalars(
            select(AttendanceRecordModel)
            .where(AttendanceRecordModel.user_id == user_id)
            .order_by(AttendanceRecordModel.created_at, AttendanceRecordModel.id)
        )
        changes = await session.scalars(
            select(AttendanceCorrectionLogModel)
            .where(AttendanceCorrectionLogModel.user_id == user_id)
            .order_by(AttendanceCorrectionLogModel.created_at, AttendanceCorrectionLogModel.id)
        )
        return {
            "attendance_records": [_record(row) for row in records],
            "attendance_record_changes": [_change(row) for row in changes],
        }


def _record(row: AttendanceRecordModel) -> dict[str, object]:
    return {
        "event_id": str(row.event_id),
        "is_author": row.is_author,
        "methods": sorted(_method(method) for method in row.methods),
        "created_at": row.created_at.isoformat(),
        "removed_at": _iso(row.removed_at),
    }


def _change(row: AttendanceCorrectionLogModel) -> dict[str, object]:
    return {
        "event_id": str(row.event_id),
        "action": row.action,
        "method": _method(row.method),
        "actor_kind": row.actor_kind,
        "created_at": row.created_at.isoformat(),
    }
