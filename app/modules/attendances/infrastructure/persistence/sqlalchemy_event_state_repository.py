from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.domain.entities import AttendanceEventState
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceEventStateModel,
)


def state_from_model(model: AttendanceEventStateModel) -> AttendanceEventState:
    return AttendanceEventState(
        event_id=model.event_id,
        organizer_id=model.organizer_id,
        start_at=model.start_at,
        end_at=model.end_at,
        qr_key_version=model.qr_key_version,
        recording_status=RecordingStatus(model.recording_status),
        confirmations_count=model.confirmations_count,
        author_record_created_at=model.author_record_created_at,
        evaluated_at=model.evaluated_at,
        cancelled_at=model.cancelled_at,
        updated_at=model.updated_at,
    )


class SqlAlchemyAttendanceEventStateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_if_absent(
        self,
        *,
        event_id: UUID,
        organizer_id: UUID,
        start_at: datetime,
        end_at: datetime,
        now: datetime,
    ) -> bool:
        result = await self._session.execute(
            insert(AttendanceEventStateModel)
            .values(
                event_id=event_id,
                organizer_id=organizer_id,
                start_at=start_at,
                end_at=end_at,
                recording_status=RecordingStatus.PENDING.value,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["event_id"])
            .returning(AttendanceEventStateModel.event_id)
        )
        return result.scalar_one_or_none() is not None

    async def get(self, event_id: UUID, *, for_update: bool = False) -> AttendanceEventState | None:
        statement = select(AttendanceEventStateModel).where(
            AttendanceEventStateModel.event_id == event_id
        )
        if for_update:
            statement = statement.with_for_update()
        model = (
            await self._session.execute(statement.execution_options(populate_existing=True))
        ).scalar_one_or_none()
        return None if model is None else state_from_model(model)

    async def set_times(
        self, event_id: UUID, *, start_at: datetime, end_at: datetime, now: datetime
    ) -> None:
        await self._session.execute(
            update(AttendanceEventStateModel)
            .where(AttendanceEventStateModel.event_id == event_id)
            .values(start_at=start_at, end_at=end_at, updated_at=now)
        )

    async def set_cancelled(self, event_id: UUID, *, cancelled_at: datetime, now: datetime) -> None:
        await self._session.execute(
            update(AttendanceEventStateModel)
            .where(
                AttendanceEventStateModel.event_id == event_id,
                AttendanceEventStateModel.cancelled_at.is_(None),
            )
            .values(cancelled_at=cancelled_at, updated_at=now)
        )
