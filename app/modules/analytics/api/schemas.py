from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.contracts.attendance_records import RecordingStatus
from app.common.pagination.schemas import PaginationMeta
from app.common.pagination.utils import build_pagination_meta
from app.common.responses.catalog_item import CatalogItem
from app.common.responses.event_ref import EventType
from app.modules.analytics.application.dto import (
    EventMetricItem,
    EventMetricPageDto,
    WeeklyMetricPageDto,
)
from app.modules.analytics.domain.entities import WeeklyMetric


class AdminAnalyticsWeeklyMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week_start: date = Field(..., description="Monday, Asia/Almaty.")
    weekly_attended_participations: int = Field(..., ge=0)
    updated_at: datetime

    @classmethod
    def from_entity(cls, week: WeeklyMetric) -> AdminAnalyticsWeeklyMetric:
        return cls(
            week_start=week.week_start,
            weekly_attended_participations=week.weekly_attended_participations,
            updated_at=week.updated_at,
        )


class AdminAnalyticsWeeklyMetricPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAnalyticsWeeklyMetric]
    last_recalculated_at: datetime | None
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, page: WeeklyMetricPageDto) -> AdminAnalyticsWeeklyMetricPageResponse:
        return cls(
            items=[AdminAnalyticsWeeklyMetric.from_entity(week) for week in page.items],
            last_recalculated_at=page.last_recalculated_at,
            pagination=build_pagination_meta(
                page=page.page_number, limit=page.limit, total_items=page.total_items
            ),
        )


class AdminAnalyticsEventMetric(BaseModel):
    """Aggregates only; the event id is the only identifier (BRQ-13 S8 step 3, R14)."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    type: EventType
    category: CatalogItem
    start_at: datetime
    recording_status: RecordingStatus
    participant_records: int = Field(..., ge=0)
    confirmations: int | None = Field(..., ge=0)
    attendance_rate_percent: int | None = Field(
        ...,
        ge=0,
        le=100,
        description='Null = "n/a" (0 confirmations) or not recorded.',
    )
    participants_at_start: int | None = Field(..., ge=0)
    capacity: int = Field(..., ge=2)
    fill_rate_percent: int | None = Field(..., ge=0, le=100)
    updated_at: datetime

    @classmethod
    def from_dto(cls, item: EventMetricItem) -> AdminAnalyticsEventMetric:
        metric = item.metric
        return cls(
            event_id=metric.event_id,
            type=EventType(metric.type.value),
            category=CatalogItem.from_value(item.category),
            start_at=metric.start_at,
            recording_status=RecordingStatus(metric.recording_status.value),
            participant_records=metric.participant_records,
            confirmations=metric.confirmations,
            attendance_rate_percent=metric.attendance_rate_percent,
            participants_at_start=metric.participants_at_start,
            capacity=metric.capacity,
            fill_rate_percent=metric.fill_rate_percent,
            updated_at=metric.updated_at,
        )


class AdminAnalyticsEventMetricPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAnalyticsEventMetric]
    last_recalculated_at: datetime | None
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, page: EventMetricPageDto) -> AdminAnalyticsEventMetricPageResponse:
        return cls(
            items=[AdminAnalyticsEventMetric.from_dto(item) for item in page.items],
            last_recalculated_at=page.last_recalculated_at,
            pagination=build_pagination_meta(
                page=page.page_number, limit=page.limit, total_items=page.total_items
            ),
        )
