"""`AttendanceRecordReader` of attendances (`_ports.md`, `attendances.md` §5.1; BRQ-06 R11, 4.6;
BRQ-08 R1, R2, AC10; BRQ-10 S4). Reads the module's own tables over the caller's session."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceEventStateModel,
    AttendanceRecordModel,
)


class AttendancesAttendanceRecordReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def has_participant_record(self, event_id: UUID) -> bool:
        """An active record of anyone but the Organizer (the author record is excluded, R11)."""
        query = select(
            exists().where(
                AttendanceRecordModel.event_id == event_id,
                AttendanceRecordModel.removed_at.is_(None),
                AttendanceRecordModel.is_author.is_(False),
            )
        )
        return bool(await self._session.scalar(query))

    async def get_recording_statuses(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, RecordingStatus]:
        """Every asked event; one attendances has not seen published yet is `pending`."""
        if not event_ids:
            return {}
        rows = await self._session.execute(
            select(
                AttendanceEventStateModel.event_id, AttendanceEventStateModel.recording_status
            ).where(AttendanceEventStateModel.event_id.in_(set(event_ids)))
        )
        statuses = {event_id: RecordingStatus(status) for event_id, status in rows}
        return {event_id: statuses.get(event_id, RecordingStatus.PENDING) for event_id in event_ids}

    async def get_user_records(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, bool]:
        """Every asked event: whether the user has an active record there, the author record
        included."""
        if not event_ids:
            return {}
        recorded = set(
            await self._session.scalars(
                select(AttendanceRecordModel.event_id).where(
                    AttendanceRecordModel.user_id == user_id,
                    AttendanceRecordModel.event_id.in_(set(event_ids)),
                    AttendanceRecordModel.removed_at.is_(None),
                )
            )
        )
        return {event_id: event_id in recorded for event_id in event_ids}
