"""`AttendanceMetricsReader` of attendances (`_ports.md`, `attendances.md` §5.1; BRQ-06 R7, R8, R9,
AC10, AC11; BRQ-13 S8). Cancelled events (A9) are never counted.

- `weekly_attended_participations`: active participant records of the events starting in the
  Asia/Almaty week (Monday to Sunday), plus the Organizer's author record of each of those events
  that is `recorded` (R7, AC10).
- `list_event_metrics`: the events starting in `[start_from, start_to)`. The rate is participant
  records over confirmations, `None` (n/a) with no confirmations or before the event is
  `recorded` (R8, AC11). Fill Rate is computed by analytics (R9).
"""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_metrics import EventAttendanceMetrics
from app.common.contracts.attendance_records import RecordingStatus
from app.modules.attendances.domain.rules.attendance_rate import attendance_rate_percent
from app.modules.attendances.domain.rules.reporting_week import reporting_week_bounds
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceEventStateModel,
    AttendanceRecordModel,
)


def _starting_between(start_from: datetime, start_to: datetime) -> Any:
    state = AttendanceEventStateModel
    return and_(
        state.start_at >= start_from, state.start_at < start_to, state.cancelled_at.is_(None)
    )


class AttendancesAttendanceMetricsReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def weekly_attended_participations(self, week_start: date) -> int:
        record, state = AttendanceRecordModel, AttendanceEventStateModel
        week_from, week_to = reporting_week_bounds(week_start)
        counted = case(
            (record.is_author.is_(False), 1),
            (state.recording_status == RecordingStatus.RECORDED.value, 1),
            else_=0,
        )
        total = await self._session.scalar(
            select(func.coalesce(func.sum(counted), 0))
            .select_from(record)
            .join(state, state.event_id == record.event_id)
            .where(record.removed_at.is_(None), _starting_between(week_from, week_to))
        )
        return int(total or 0)

    async def list_event_metrics(
        self, start_from: datetime, start_to: datetime
    ) -> Sequence[EventAttendanceMetrics]:
        record, state = AttendanceRecordModel, AttendanceEventStateModel
        participant_records = (
            select(record.event_id, func.count().label("records"))
            .where(record.removed_at.is_(None), record.is_author.is_(False))
            .group_by(record.event_id)
            .subquery()
        )
        rows = await self._session.execute(
            select(
                state.event_id,
                state.start_at,
                state.recording_status,
                func.coalesce(participant_records.c.records, 0),
                state.confirmations_count,
            )
            .outerjoin(participant_records, participant_records.c.event_id == state.event_id)
            .where(_starting_between(start_from, start_to))
            .order_by(state.start_at, state.event_id)
        )
        return [
            EventAttendanceMetrics(
                event_id=event_id,
                start_at=start_at,
                recording_status=RecordingStatus(status),
                participant_records=int(records),
                confirmations=confirmations,
                attendance_rate_percent=(
                    attendance_rate_percent(int(records), confirmations)
                    if status == RecordingStatus.RECORDED.value
                    else None
                ),
            )
            for event_id, start_at, status, records, confirmations in rows
        ]
