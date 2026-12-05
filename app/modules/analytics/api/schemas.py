from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, RootModel

from app.common.contracts.attendance_records import RecordingStatus
from app.common.localization.service import translate
from app.common.pagination.schemas import PaginationMeta
from app.common.pagination.utils import build_pagination_meta
from app.common.responses.catalog_item import CatalogItem
from app.common.responses.event_ref import EventType
from app.modules.analytics.application.dto import (
    CounterPageDto,
    EventMetricItem,
    EventMetricPageDto,
    KzDailyCountPage,
    KzGuestEstimate,
    KzUserCountSummary,
    WeeklyMetricPageDto,
)
from app.modules.analytics.domain.entities import (
    DailyCounter,
    Funnel,
    FunnelSteps,
    StoredKzDailyCount,
    WeeklyMetric,
)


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


# Contract schemas of analytics.admin.yaml (regulator counter); class names match the component
# names. Counts, days and averages only (BRQ-13 R14).

GUEST_ESTIMATE_BASIS_KEY = "analytics_guest_estimate_basis"


def _number(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


class AdminAnalyticsGuestEstimate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    average_daily_last_month: float | None = Field(..., ge=0)
    is_estimate: Literal[True]
    basis: str = Field(..., description="Localized explanation of the estimate.")

    @classmethod
    def from_dto(cls, dto: KzGuestEstimate) -> AdminAnalyticsGuestEstimate:
        return cls(
            average_daily_last_month=_number(dto.average_daily_last_month),
            is_estimate=True,
            basis=translate(GUEST_ESTIMATE_BASIS_KEY).format(
                views_per_session=dto.views_per_session
            ),
        )


class AdminAnalyticsKzUserCountSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    last_month: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    average_daily_last_month: float | None = Field(..., ge=0)
    average_monthly_last_6_months: float | None = Field(..., ge=0)
    months_included: int = Field(..., ge=0, le=6)
    latest_day: date | None
    latest_count: int | None = Field(..., ge=0)
    rolling_30_day_average: float | None = Field(..., ge=0)
    alert_threshold: Literal[80000]
    threshold_exceeded: bool
    guest_estimate: AdminAnalyticsGuestEstimate | None
    method_version: str = Field(..., max_length=20)

    @classmethod
    def from_dto(cls, dto: KzUserCountSummary) -> AdminAnalyticsKzUserCountSummaryResponse:
        return cls(
            last_month=dto.last_month,
            average_daily_last_month=_number(dto.average_daily_last_month),
            average_monthly_last_6_months=_number(dto.average_monthly_last_6_months),
            months_included=dto.months_included,
            latest_day=dto.latest_day,
            latest_count=dto.latest_count,
            rolling_30_day_average=_number(dto.rolling_30_day_average),
            alert_threshold=80000,
            threshold_exceeded=dto.threshold_exceeded,
            guest_estimate=(
                None
                if dto.guest_estimate is None
                else AdminAnalyticsGuestEstimate.from_dto(dto.guest_estimate)
            ),
            method_version=dto.method_version,
        )


class AdminAnalyticsKzDailyCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    count: int = Field(..., ge=0)
    method_version: str = Field(..., max_length=20)
    computed_at: datetime

    @classmethod
    def from_entity(cls, row: StoredKzDailyCount) -> AdminAnalyticsKzDailyCount:
        return cls(
            day=row.day,
            count=row.count,
            method_version=row.method_version,
            computed_at=row.computed_at,
        )


class AdminAnalyticsKzDailyCountPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAnalyticsKzDailyCount]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: KzDailyCountPage) -> AdminAnalyticsKzDailyCountPageResponse:
        return cls(
            items=[AdminAnalyticsKzDailyCount.from_entity(row) for row in dto.items],
            pagination=build_pagination_meta(
                page=dto.page_number, limit=dto.limit, total_items=dto.total_items
            ),
        )


# `attend` is counted on the server only and is not a client name (Q-ANALYTICS-1).
AnalyticsEventName = Literal[
    "screen_view", "event_view", "join", "confirm", "create", "publish", "report", "share_opened"
]


class AnalyticsScreen(RootModel[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")]]):
    """Screen route name from a fixed client list (e.g. feed, event_detail); never contains ids."""


class AnalyticsEventItem(BaseModel):
    """Occurrences of one name in one UTC hour with non-identifying parameters (S4 step 2)."""

    model_config = ConfigDict(extra="forbid")

    name: AnalyticsEventName
    hour: datetime = Field(
        description=(
            "Start of the UTC hour of the occurrence (minutes and seconds zero); "
            "not older than 48 h."
        )
    )
    screen: AnalyticsScreen | None = Field(description="Only for screen_view.")
    category_id: UUID | None = Field(description="Event category (catalog id, not personal data).")
    event_type: EventType | None
    count: int = Field(
        ge=1,
        le=100,
        description="Occurrences pre-aggregated on the device for this hour and parameters.",
    )


class AnalyticsEventBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[AnalyticsEventItem] = Field(min_length=1, max_length=100)


# Contract schemas of analytics.admin.yaml (funnel and daily counters); class names match the
# component names. Days, counter dimensions and counts only (BRQ-14 R10; BRQ-13 R14).


class AdminAnalyticsCounterName(StrEnum):
    SCREEN_VIEW = "screen_view"
    EVENT_VIEW = "event_view"
    JOIN = "join"
    CONFIRM = "confirm"
    ATTEND = "attend"
    CREATE = "create"
    PUBLISH = "publish"
    REPORT = "report"
    SHARE_OPENED = "share_opened"


class AdminAnalyticsFunnelSteps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: int = Field(..., ge=0)
    join: int = Field(..., ge=0)
    confirm: int = Field(..., ge=0)
    attend: int = Field(..., ge=0)

    @classmethod
    def from_entity(cls, steps: FunnelSteps) -> AdminAnalyticsFunnelSteps:
        return cls(view=steps.view, join=steps.join, confirm=steps.confirm, attend=steps.attend)


class AdminAnalyticsFunnelDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    steps: AdminAnalyticsFunnelSteps


class AdminAnalyticsFunnelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_day: date = Field(..., alias="from")
    to_day: date = Field(..., alias="to")
    totals: AdminAnalyticsFunnelSteps
    days: list[AdminAnalyticsFunnelDay]

    @classmethod
    def from_entity(cls, funnel: Funnel) -> AdminAnalyticsFunnelResponse:
        return cls.model_validate(
            {
                "from": funnel.period.first_day,
                "to": funnel.period.last_day,
                "totals": AdminAnalyticsFunnelSteps.from_entity(funnel.totals),
                "days": [
                    AdminAnalyticsFunnelDay(
                        day=item.day, steps=AdminAnalyticsFunnelSteps.from_entity(item.steps)
                    )
                    for item in funnel.days
                ],
            }
        )


class AdminAnalyticsCounter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    name: AdminAnalyticsCounterName
    platform: Literal["ios", "android", "web"] | None = Field(
        ..., description="Null for server-side counters (attend)."
    )
    app_version: str | None = Field(..., max_length=20)
    screen: str | None = Field(..., max_length=40)
    category_id: UUID | None
    event_type: Literal["public", "private"] | None
    count: int = Field(..., ge=0)

    @classmethod
    def from_entity(cls, counter: DailyCounter) -> AdminAnalyticsCounter:
        key = counter.key
        return cls.model_validate(
            {
                "day": key.day,
                "name": key.name.value,
                "platform": key.platform,
                "app_version": key.app_version,
                "screen": key.screen,
                "category_id": key.category_id,
                "event_type": key.event_type,
                "count": counter.count,
            }
        )


class AdminAnalyticsCounterPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAnalyticsCounter]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, page: CounterPageDto) -> AdminAnalyticsCounterPageResponse:
        return cls(
            items=[AdminAnalyticsCounter.from_entity(item) for item in page.items],
            pagination=build_pagination_meta(
                page=page.page_number, limit=page.limit, total_items=page.total_items
            ),
        )
