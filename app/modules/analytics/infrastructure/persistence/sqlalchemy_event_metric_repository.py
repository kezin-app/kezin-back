from collections.abc import Sequence
from datetime import date
from typing import Final
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.entities import EventMetric, WeekEventCounts
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import EventMetricModel

_EVENT_LOCK_PREFIX: Final = "analytics.event_metrics:"


def _entity(model: EventMetricModel) -> EventMetric:
    return EventMetric(
        event_id=model.event_id,
        type=EventType(model.type),
        category_id=model.category_id,
        start_at=model.start_at,
        week_start=model.week_start,
        recording_status=MetricRecordingStatus(model.recording_status),
        participant_records=model.participant_records,
        author_record=model.author_record,
        confirmations=model.confirmations,
        attendance_rate_percent=model.attendance_rate_percent,
        participants_at_start=model.participants_at_start,
        capacity=model.capacity,
        fill_rate_percent=model.fill_rate_percent,
        updated_at=model.updated_at,
    )


class SqlAlchemyEventMetricRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_event(self, event_id: UUID) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{_EVENT_LOCK_PREFIX}{event_id}"},
        )

    async def get(self, event_id: UUID) -> EventMetric | None:
        model = await self._session.scalar(
            select(EventMetricModel)
            .where(EventMetricModel.event_id == event_id)
            .execution_options(populate_existing=True)
        )
        return None if model is None else _entity(model)

    async def save(self, metric: EventMetric) -> None:
        values = {
            "event_id": metric.event_id,
            "type": metric.type.value,
            "category_id": metric.category_id,
            "start_at": metric.start_at,
            "week_start": metric.week_start,
            "recording_status": metric.recording_status.value,
            "participant_records": metric.participant_records,
            "author_record": metric.author_record,
            "confirmations": metric.confirmations,
            "attendance_rate_percent": metric.attendance_rate_percent,
            "participants_at_start": metric.participants_at_start,
            "capacity": metric.capacity,
            "fill_rate_percent": metric.fill_rate_percent,
            "updated_at": metric.updated_at,
        }
        statement = insert(EventMetricModel).values(**values)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[EventMetricModel.event_id],
                set_={key: value for key, value in values.items() if key != "event_id"},
            )
        )

    async def delete(self, event_id: UUID) -> EventMetric | None:
        model = await self._session.scalar(
            delete(EventMetricModel)
            .where(EventMetricModel.event_id == event_id)
            .returning(EventMetricModel)
        )
        return None if model is None else _entity(model)

    async def list_week_counts(self, week_start: date) -> Sequence[WeekEventCounts]:
        rows = await self._session.execute(
            select(
                EventMetricModel.recording_status,
                EventMetricModel.participant_records,
                EventMetricModel.author_record,
            )
            .where(EventMetricModel.week_start == week_start)
            .order_by(EventMetricModel.event_id)
        )
        return [
            WeekEventCounts(
                recording_status=MetricRecordingStatus(status),
                participant_records=records,
                author_record=author,
            )
            for status, records, author in rows
        ]
