from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attendances.domain.entities import AttendanceRecord
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceRecordModel,
)


def record_from_model(model: AttendanceRecordModel) -> AttendanceRecord:
    return AttendanceRecord(
        id=model.id,
        event_id=model.event_id,
        user_id=model.user_id,
        is_author=model.is_author,
        methods=frozenset(AttendanceMethod(method) for method in model.methods),
        created_at=model.created_at,
        created_by=model.created_by,
        removed_at=model.removed_at,
        updated_at=model.updated_at,
    )


class SqlAlchemyAttendanceRecordRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active(self, event_id: UUID, user_id: UUID) -> AttendanceRecord | None:
        model = (
            await self._session.execute(
                select(AttendanceRecordModel).where(
                    AttendanceRecordModel.event_id == event_id,
                    AttendanceRecordModel.user_id == user_id,
                    AttendanceRecordModel.removed_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        return None if model is None else record_from_model(model)

    async def count_active(self, event_id: UUID, *, include_author: bool) -> int:
        statement = (
            select(func.count())
            .select_from(AttendanceRecordModel)
            .where(
                AttendanceRecordModel.event_id == event_id,
                AttendanceRecordModel.removed_at.is_(None),
            )
        )
        if not include_author:
            statement = statement.where(AttendanceRecordModel.is_author.is_(False))
        return int((await self._session.execute(statement)).scalar_one())
