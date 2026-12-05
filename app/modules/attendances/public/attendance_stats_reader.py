"""`AttendanceStatsReader` of attendances (`_ports.md`, `attendances.md` §5.1; BRQ-02 R2, R3, R15,
AC3, AC4, AC20; BRQ-06 R10, R11, AC9).

- `events_attended`: the user's active participant records on events that are not cancelled, plus
  the user's author records on events they held that are `recorded` (R15). Joins and
  confirmations never count (R10).
- Organizer figures: only the user's `recorded`, not cancelled events count. Participant records
  exclude the author record; confirmations are the snapshot taken at evaluation.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.modules.attendances.domain.rules.attendance_rate import profile_attendance_rate_percent
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceEventStateModel,
    AttendanceRecordModel,
)

_RECORDED = RecordingStatus.RECORDED.value
_NOT_RECORDED = RecordingStatus.NOT_RECORDED.value


class AttendancesAttendanceStatsReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_profile_stats(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, ProfileAttendanceStats]:
        if not user_ids:
            return {}
        ids = set(user_ids)
        attended = await self._events_attended(ids)
        held = await self._held(ids)
        stats: dict[UUID, ProfileAttendanceStats] = {}
        for user_id in user_ids:
            events_held, records, confirmations = held.get(user_id, (0, 0, 0))
            stats[user_id] = ProfileAttendanceStats(
                events_attended=attended.get(user_id, 0),
                recorded_events_held=events_held,
                participant_records_on_held=records,
                confirmations_on_held=confirmations,
                attendance_rate_percent=profile_attendance_rate_percent(
                    events_held, records, confirmations
                ),
            )
        return stats

    async def _events_attended(self, user_ids: set[UUID]) -> dict[UUID, int]:
        record, state = AttendanceRecordModel, AttendanceEventStateModel
        rows = await self._session.execute(
            select(record.user_id, func.count(func.distinct(record.event_id)))
            .join(state, state.event_id == record.event_id)
            .where(
                record.user_id.in_(user_ids),
                record.removed_at.is_(None),
                state.cancelled_at.is_(None),
                or_(
                    and_(record.is_author.is_(False), state.recording_status != _NOT_RECORDED),
                    and_(record.is_author.is_(True), state.recording_status == _RECORDED),
                ),
            )
            .group_by(record.user_id)
        )
        return {user_id: int(count) for user_id, count in rows}

    async def _held(self, user_ids: set[UUID]) -> dict[UUID, tuple[int, int, int]]:
        record, state = AttendanceRecordModel, AttendanceEventStateModel
        participant_records = (
            select(record.event_id, func.count().label("records"))
            .where(record.removed_at.is_(None), record.is_author.is_(False))
            .group_by(record.event_id)
            .subquery()
        )
        rows = await self._session.execute(
            select(
                state.organizer_id,
                func.count(state.event_id),
                func.coalesce(func.sum(participant_records.c.records), 0),
                func.coalesce(func.sum(func.coalesce(state.confirmations_count, 0)), 0),
            )
            .outerjoin(participant_records, participant_records.c.event_id == state.event_id)
            .where(
                state.organizer_id.in_(user_ids),
                state.recording_status == _RECORDED,
                state.cancelled_at.is_(None),
            )
            .group_by(state.organizer_id)
        )
        return {
            organizer_id: (int(events), int(records), int(confirmations))
            for organizer_id, events, records, confirmations in rows
        }
