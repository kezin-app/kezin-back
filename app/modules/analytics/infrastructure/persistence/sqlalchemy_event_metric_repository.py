from collections.abc import Sequence
from datetime import date
from typing import Any, Final
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.entities import (
    EventMetric,
    EventMetricFilter,
    MetricsOrder,
    MetricsWindow,
    WeekEventCounts,
)
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.domain.rules.metrics_query import period_instants
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import EventMetricModel

_EVENT_LOCK_PREFIX: Final = "analytics.event_metrics:"
_SORT_COLUMNS: Final[dict[str, Any]] = {
    "start_at": EventMetricModel.start_at,
    "attendance_rate_percent": EventMetricModel.attendance_rate_percent,
    "fill_rate_percent": EventMetricModel.fill_rate_percent,
}


def _matching(filters: EventMetricFilter) -> list[Any]:
    start, end = period_instants(filters.period)
    conditions: list[Any] = [EventMetricModel.start_at >= start, EventMetricModel.start_at < end]
    if filters.event_type is not None:
        conditions.append(EventMetricModel.type == filters.event_type.value)
    if filters.category_id is not None:
        conditions.append(EventMetricModel.category_id == filters.category_id)
    if filters.recording_status is not None:
        conditions.append(EventMetricModel.recording_status == filters.recording_status.value)
    return conditions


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

    async def list_metrics(
        self, filters: EventMetricFilter, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[EventMetric], int]:
        column = _SORT_COLUMNS[order.sort_key]
        conditions = _matching(filters)
        total = await self._session.scalar(
            select(func.count()).select_from(EventMetricModel).where(*conditions)
        )
        statement = (
            select(EventMetricModel)
            .where(*conditions)
            .order_by(
                (column.desc() if order.descending else column.asc()).nulls_last(),
                EventMetricModel.event_id,
            )
            .offset(window.offset)
            .limit(window.limit)
            .execution_options(populate_existing=True)
        )
        models = (await self._session.scalars(statement)).all()
        return [_entity(model) for model in models], int(total or 0)
