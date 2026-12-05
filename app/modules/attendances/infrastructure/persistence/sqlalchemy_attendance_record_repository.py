from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attendances.domain.entities import CorrectionLogEntry
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
    AttendanceRecordModel,
)


class SqlAlchemyAttendanceRecordRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_author_record(
        self, *, event_id: UUID, organizer_id: UUID, now: datetime
    ) -> UUID | None:
        result = await self._session.execute(
            insert(AttendanceRecordModel)
            .values(
                id=uuid4(),
                event_id=event_id,
                user_id=organizer_id,
                is_author=True,
                methods=[AttendanceMethod.AUTHOR.value],
                created_at=now,
                created_by=organizer_id,
                updated_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=["event_id", "user_id"],
                index_where=text("removed_at IS NULL"),
            )
            .returning(AttendanceRecordModel.id)
        )
        return result.scalar_one_or_none()

    async def add_correction_log(self, entry: CorrectionLogEntry) -> None:
        self._session.add(
            AttendanceCorrectionLogModel(
                id=uuid4(),
                record_id=entry.record_id,
                event_id=entry.event_id,
                user_id=entry.user_id,
                actor_id=entry.actor_id,
                actor_kind=entry.actor_kind.value,
                action=entry.action.value,
                method=entry.method.value,
                reason=entry.reason,
                case_id=entry.case_id,
                created_at=entry.created_at,
            )
        )
        await self._session.flush()

    async def list_participant_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        rows = await self._session.scalars(
            select(AttendanceRecordModel.user_id)
            .where(
                AttendanceRecordModel.event_id == event_id,
                AttendanceRecordModel.removed_at.is_(None),
                AttendanceRecordModel.is_author.is_(False),
            )
            .order_by(AttendanceRecordModel.user_id)
        )
        return list(rows)
