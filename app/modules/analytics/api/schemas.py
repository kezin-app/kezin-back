from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.common.localization.service import translate
from app.common.pagination.schemas import PaginationMeta
from app.common.pagination.utils import build_pagination_meta
from app.modules.analytics.application.dto import (
    KzDailyCountPage,
    KzGuestEstimate,
    KzUserCountSummary,
)
from app.modules.analytics.domain.entities import StoredKzDailyCount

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
