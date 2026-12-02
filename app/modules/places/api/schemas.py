from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.contracts.catalogs import CatalogItemValue
from app.common.pagination.schemas import PaginationMeta
from app.common.responses.address import Address, GeoPoint
from app.common.responses.catalog_item import CatalogItem
from app.common.responses.person_ref import MediaImage
from app.modules.places.application.dto import (
    AccessRuleDto,
    DayHoursDto,
    HoursExceptionDto,
    PlaceCardDto,
    PlaceCardPageDto,
    PlaceDetailDto,
    TimeIntervalDto,
    WeeklyHoursDto,
)

# Contract schemas of places.yaml; class names match the component names.

PlaceKind = Literal["nature", "venue"]
PlaceSubtype = Literal[
    "mountain", "trail", "park", "lake", "cafe", "anticafe", "sports_hall", "studio", "other"
]


class PlaceAvailability(StrEnum):
    """Whether the place is open for the whole requested interval, from the stored hours or
    season. Informational only (BRQ-04 R14)."""

    OPEN = "open"
    CLOSED = "closed"
    CLOSED_FOR_SEASON = "closed_for_season"
    UNKNOWN = "unknown"


TIME_PATTERN = r"^([01]\d|2[0-4]):[0-5]\d$"


class PlaceTimeInterval(BaseModel):
    """An opening interval; `closes` earlier than `opens` means after midnight."""

    model_config = ConfigDict(extra="forbid")

    opens: str = Field(..., pattern=TIME_PATTERN, description="Local time Asia/Almaty, HH:MM.")
    closes: str = Field(
        ..., pattern=TIME_PATTERN, description="Local time Asia/Almaty, HH:MM; 24:00 = end of day."
    )

    @classmethod
    def from_dto(cls, dto: TimeIntervalDto) -> PlaceTimeInterval:
        return cls(opens=dto.opens, closes=dto.closes)


class PlaceDayHours(BaseModel):
    """Hours of one calendar day (Asia/Almaty)."""

    model_config = ConfigDict(extra="forbid")

    date: date
    is_closed: bool
    intervals: list[PlaceTimeInterval]
    is_exception: bool = Field(
        ..., description="True when an exception (holiday, special day) replaces the weekly hours."
    )
    note: str | None = Field(..., min_length=1, max_length=200)

    @classmethod
    def from_dto(cls, dto: DayHoursDto) -> PlaceDayHours:
        return cls(
            date=dto.on_date,
            is_closed=dto.is_closed,
            intervals=[PlaceTimeInterval.from_dto(item) for item in dto.intervals],
            is_exception=dto.is_exception,
            note=dto.note,
        )


class PlaceAccessRule(BaseModel):
    """Access rules of a nature place, shown as provided by the park."""

    model_config = ConfigDict(extra="forbid")

    season_text: str | None = Field(..., min_length=1, max_length=200)
    season_start: str | None = Field(..., min_length=5, max_length=5, pattern=r"^\d{2}-\d{2}$")
    season_end: str | None = Field(..., min_length=5, max_length=5, pattern=r"^\d{2}-\d{2}$")
    entry_text: str | None = Field(..., min_length=1, max_length=300)
    pass_required: bool

    @classmethod
    def from_dto(cls, dto: AccessRuleDto) -> PlaceAccessRule:
        return cls(
            season_text=dto.season_text,
            season_start=dto.season_start,
            season_end=dto.season_end,
            entry_text=dto.entry_text,
            pass_required=dto.pass_required,
        )


class PlaceCard(BaseModel):
    """A place tile or picker row."""

    model_config = ConfigDict(extra="forbid")

    place_id: UUID
    name: str = Field(..., min_length=1, max_length=120)
    kind: PlaceKind
    subtype: PlaceSubtype
    kind_label: str = Field(..., min_length=1, max_length=80)
    cover: MediaImage | None
    city: CatalogItem
    district: CatalogItem | None
    address: Address
    short_description: str | None = Field(..., min_length=1, max_length=300)
    hours_on_date: PlaceDayHours | None
    access: PlaceAccessRule | None
    availability: PlaceAvailability | None
    checked_at: date | None = Field(
        ..., description="Date of the last check of hours or access; shown as a data date."
    )
    upcoming_events_count: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: PlaceCardDto) -> PlaceCard:
        return cls.model_validate(_card_fields(dto))


def _card_fields(dto: PlaceCardDto) -> dict[str, object]:
    return {
        "place_id": dto.place_id,
        "name": dto.name,
        "kind": dto.kind,
        "subtype": dto.subtype,
        "kind_label": dto.kind_label,
        "cover": MediaImage.from_value(dto.cover) if dto.cover else None,
        "city": _catalog_item(dto.city),
        "district": _catalog_item(dto.district) if dto.district else None,
        "address": Address(
            text=dto.address.text, point=GeoPoint(lat=dto.address.lat, lng=dto.address.lng)
        ),
        "short_description": dto.short_description,
        "hours_on_date": PlaceDayHours.from_dto(dto.hours_on_date) if dto.hours_on_date else None,
        "access": PlaceAccessRule.from_dto(dto.access) if dto.access else None,
        "availability": dto.availability,
        "checked_at": dto.checked_at,
        "upcoming_events_count": dto.upcoming_events_count,
    }


def _catalog_item(value: CatalogItemValue) -> CatalogItem:
    return CatalogItem.from_value(value)


class PlaceCardPageResponse(BaseModel):
    """Page of place cards."""

    model_config = ConfigDict(extra="forbid")

    items: list[PlaceCard]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: PlaceCardPageDto) -> PlaceCardPageResponse:
        return cls(
            items=[PlaceCard.from_dto(item) for item in dto.items], pagination=dto.pagination
        )


class PlaceWeeklyHours(BaseModel):
    """Weekly opening hours of a venue; an empty list is a closed weekday."""

    model_config = ConfigDict(extra="forbid")

    monday: list[PlaceTimeInterval]
    tuesday: list[PlaceTimeInterval]
    wednesday: list[PlaceTimeInterval]
    thursday: list[PlaceTimeInterval]
    friday: list[PlaceTimeInterval]
    saturday: list[PlaceTimeInterval]
    sunday: list[PlaceTimeInterval]

    @classmethod
    def from_dto(cls, dto: WeeklyHoursDto) -> PlaceWeeklyHours:
        monday, tuesday, wednesday, thursday, friday, saturday, sunday = (
            [PlaceTimeInterval.from_dto(item) for item in day] for day in dto.days
        )
        return cls(
            monday=monday,
            tuesday=tuesday,
            wednesday=wednesday,
            thursday=thursday,
            friday=friday,
            saturday=saturday,
            sunday=sunday,
        )


class PlaceHoursException(BaseModel):
    """A dated exception to the weekly hours."""

    model_config = ConfigDict(extra="forbid")

    date: date
    is_closed: bool
    intervals: list[PlaceTimeInterval]
    note: str | None = Field(..., min_length=1, max_length=200)

    @classmethod
    def from_dto(cls, dto: HoursExceptionDto) -> PlaceHoursException:
        return cls(
            date=dto.on_date,
            is_closed=dto.is_closed,
            intervals=[PlaceTimeInterval.from_dto(item) for item in dto.intervals],
            note=dto.note,
        )


class PlaceDetailResponse(PlaceCard):
    """Place details; an archived place stays readable by id so event pages keep working."""

    photos: list[MediaImage] = Field(..., max_length=10)
    description: str | None = Field(..., min_length=1, max_length=2000)
    weekly_hours: PlaceWeeklyHours | None
    hours_exceptions: list[PlaceHoursException]
    how_to_get: str | None = Field(..., min_length=1, max_length=1000)
    tips: str | None = Field(..., min_length=1, max_length=1000)
    categories: list[CatalogItem]
    state: Literal["active", "archived"]

    @classmethod
    def from_detail(cls, dto: PlaceDetailDto) -> PlaceDetailResponse:
        return cls.model_validate(
            {
                **_card_fields(dto.card),
                "photos": [MediaImage.from_value(photo) for photo in dto.photos],
                "description": dto.description,
                "weekly_hours": (
                    PlaceWeeklyHours.from_dto(dto.weekly_hours) if dto.weekly_hours else None
                ),
                "hours_exceptions": [PlaceHoursException.from_dto(e) for e in dto.hours_exceptions],
                "how_to_get": dto.how_to_get,
                "tips": dto.tips,
                "categories": [_catalog_item(item) for item in dto.categories],
                "state": dto.state,
            }
        )
