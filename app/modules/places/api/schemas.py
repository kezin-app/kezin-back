from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.common.contracts.catalogs import CatalogItemValue
from app.common.pagination.schemas import PaginationMeta
from app.common.responses.address import Address, GeoPoint
from app.common.responses.catalog_item import CatalogItem
from app.common.responses.person_ref import MediaImage
from app.modules.places.application.dto import (
    AccessRuleDto,
    AdminAccessDto,
    AdminHoursExceptionDto,
    AdminPhotoInputDto,
    AdminPlaceDto,
    AdminPlaceListItemDto,
    AdminPlaceListPageDto,
    AdminPlacePhotoDto,
    AdminStaffRefDto,
    DayHoursDto,
    HoursExceptionDto,
    PlaceCardDto,
    PlaceCardPageDto,
    PlaceDetailDto,
    TimeIntervalDto,
    UpsertPlaceCommand,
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


# Contract schemas of places.admin.yaml.

ADMIN_TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"
ADMIN_SEASON_BOUND_PATTERN = r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$"
AdminPlaceKind = PlaceKind
AdminPlaceSubtype = PlaceSubtype
AdminPlaceState = Literal["active", "archived"]


class AdminPlaceStaffRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., max_length=40)

    @classmethod
    def from_dto(cls, dto: AdminStaffRefDto) -> AdminPlaceStaffRef:
        return cls(user_id=dto.user_id, display_name=dto.display_name)


class AdminPlaceNames(BaseModel):
    """Name in RU/KK/EN, all required (BRQ-13 S6 step 1)."""

    model_config = ConfigDict(extra="forbid")

    ru: str = Field(..., min_length=1, max_length=120)
    kk: str = Field(..., min_length=1, max_length=120)
    en: str = Field(..., min_length=1, max_length=120)


class AdminPlaceText(BaseModel):
    """Curated text; ru required, kk and en optional (Decision Q-PLACES-1). No machine translation."""

    model_config = ConfigDict(extra="forbid")

    ru: str = Field(..., min_length=1, max_length=2000)
    kk: str | None = Field(..., max_length=2000)
    en: str | None = Field(..., max_length=2000)


class AdminPlaceAltText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ru: str = Field(..., min_length=1, max_length=120)
    kk: str | None = Field(..., max_length=120)
    en: str | None = Field(..., max_length=120)


class AdminPlaceInterval(BaseModel):
    """Local time Asia/Almaty; closes before opens means after midnight."""

    model_config = ConfigDict(extra="forbid")

    opens: str = Field(..., pattern=ADMIN_TIME_PATTERN)
    closes: str = Field(..., pattern=ADMIN_TIME_PATTERN)

    @classmethod
    def from_dto(cls, dto: TimeIntervalDto) -> AdminPlaceInterval:
        return cls(opens=dto.opens, closes=dto.closes)


class AdminPlaceWeeklyHours(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monday: list[AdminPlaceInterval]
    tuesday: list[AdminPlaceInterval]
    wednesday: list[AdminPlaceInterval]
    thursday: list[AdminPlaceInterval]
    friday: list[AdminPlaceInterval]
    saturday: list[AdminPlaceInterval]
    sunday: list[AdminPlaceInterval]

    @classmethod
    def from_dto(cls, dto: WeeklyHoursDto) -> AdminPlaceWeeklyHours:
        monday, tuesday, wednesday, thursday, friday, saturday, sunday = (
            [AdminPlaceInterval.from_dto(item) for item in day] for day in dto.days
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


class AdminPlaceHoursException(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    is_closed: bool
    intervals: list[AdminPlaceInterval]
    note: AdminPlaceText | None

    @classmethod
    def from_dto(cls, dto: AdminHoursExceptionDto) -> AdminPlaceHoursException:
        return cls(
            date=dto.on_date,
            is_closed=dto.is_closed,
            intervals=[AdminPlaceInterval.from_dto(item) for item in dto.intervals],
            note=AdminPlaceText.model_validate(dto.note) if dto.note else None,
        )


class AdminPlaceAccess(BaseModel):
    """Access rules of a nature place (season, entry, pass required). Trace BRQ-04 4.7."""

    model_config = ConfigDict(extra="forbid")

    season_text: AdminPlaceText | None
    season_start: str | None = Field(..., pattern=ADMIN_SEASON_BOUND_PATTERN)
    season_end: str | None = Field(..., pattern=ADMIN_SEASON_BOUND_PATTERN)
    entry_text: AdminPlaceText | None
    pass_required: bool

    @classmethod
    def from_dto(cls, dto: AdminAccessDto) -> AdminPlaceAccess:
        return cls(
            season_text=AdminPlaceText.model_validate(dto.season_text) if dto.season_text else None,
            season_start=dto.season_start,
            season_end=dto.season_end,
            entry_text=AdminPlaceText.model_validate(dto.entry_text) if dto.entry_text else None,
            pass_required=dto.pass_required,
        )


class AdminPlacePhoto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: MediaImage
    alt_text: AdminPlaceAltText

    @classmethod
    def from_dto(cls, dto: AdminPlacePhotoDto) -> AdminPlacePhoto:
        return cls(
            image=MediaImage.from_value(dto.image),
            alt_text=AdminPlaceAltText.model_validate(dto.alt_text),
        )


def _text(value: object) -> AdminPlaceText | None:
    return AdminPlaceText.model_validate(value) if value else None


class AdminPlaceResponse(BaseModel):
    """Every curated field of one place."""

    model_config = ConfigDict(extra="forbid")

    place_id: UUID
    state: AdminPlaceState
    city: CatalogItem
    district: CatalogItem | None
    kind: AdminPlaceKind
    subtype: AdminPlaceSubtype
    names: AdminPlaceNames
    short_description: AdminPlaceText | None
    description: AdminPlaceText | None
    address: str = Field(..., max_length=300)
    point: GeoPoint
    opening_hours: AdminPlaceWeeklyHours | None
    hours_exceptions: list[AdminPlaceHoursException]
    access: AdminPlaceAccess | None
    how_to_get: AdminPlaceText | None
    tips: AdminPlaceText | None
    photos: list[AdminPlacePhoto]
    categories: list[CatalogItem]
    checked_at: date | None
    not_checked_90_days: bool = Field(
        ..., description="checked_at is null or older than 90 days (BRQ-13 S6 step 2)."
    )
    upcoming_events_count: int = Field(..., ge=0)
    archived_at: datetime | None
    created_by: AdminPlaceStaffRef | None
    updated_by: AdminPlaceStaffRef | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminPlaceDto) -> AdminPlaceResponse:
        return cls(
            place_id=dto.place_id,
            state=dto.state,  # type: ignore[arg-type]
            city=CatalogItem.from_value(dto.city),
            district=CatalogItem.from_value(dto.district) if dto.district else None,
            kind=dto.kind,  # type: ignore[arg-type]
            subtype=dto.subtype,  # type: ignore[arg-type]
            names=AdminPlaceNames.model_validate(dto.names),
            short_description=_text(dto.short_description),
            description=_text(dto.description),
            address=dto.address,
            point=GeoPoint(lat=dto.lat, lng=dto.lng),
            opening_hours=(
                AdminPlaceWeeklyHours.from_dto(dto.opening_hours) if dto.opening_hours else None
            ),
            hours_exceptions=[AdminPlaceHoursException.from_dto(i) for i in dto.hours_exceptions],
            access=AdminPlaceAccess.from_dto(dto.access) if dto.access else None,
            how_to_get=_text(dto.how_to_get),
            tips=_text(dto.tips),
            photos=[AdminPlacePhoto.from_dto(item) for item in dto.photos],
            categories=[CatalogItem.from_value(item) for item in dto.categories],
            checked_at=dto.checked_at,
            not_checked_90_days=dto.not_checked_90_days,
            upcoming_events_count=dto.upcoming_events_count,
            archived_at=dto.archived_at,
            created_by=AdminPlaceStaffRef.from_dto(dto.created_by) if dto.created_by else None,
            updated_by=AdminPlaceStaffRef.from_dto(dto.updated_by) if dto.updated_by else None,
            created_at=dto.created_at,
            updated_at=dto.updated_at,
        )


class AdminPlaceListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place_id: UUID
    name: str = Field(..., description="Localized for Accept-Language.")
    kind: AdminPlaceKind
    subtype: AdminPlaceSubtype
    district: CatalogItem | None
    state: AdminPlaceState
    cover: MediaImage | None
    checked_at: date | None
    not_checked_90_days: bool
    updated_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminPlaceListItemDto) -> AdminPlaceListItem:
        return cls(
            place_id=dto.place_id,
            name=dto.name,
            kind=dto.kind,  # type: ignore[arg-type]
            subtype=dto.subtype,  # type: ignore[arg-type]
            district=CatalogItem.from_value(dto.district) if dto.district else None,
            state=dto.state,  # type: ignore[arg-type]
            cover=MediaImage.from_value(dto.cover) if dto.cover else None,
            checked_at=dto.checked_at,
            not_checked_90_days=dto.not_checked_90_days,
            updated_at=dto.updated_at,
        )


class AdminPlacePageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminPlaceListItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AdminPlaceListPageDto) -> AdminPlacePageResponse:
        return cls(
            items=[AdminPlaceListItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class AdminPlacePhotoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    alt_text: AdminPlaceAltText


class AdminPlaceUpsertRequest(BaseModel):
    """The curated fields of a place; an update replaces every one of them."""

    model_config = ConfigDict(extra="forbid")

    city_id: UUID
    district_id: UUID | None = Field(..., description="Null: derived from the point.")
    kind: AdminPlaceKind
    subtype: AdminPlaceSubtype
    names: AdminPlaceNames
    short_description: AdminPlaceText | None
    description: AdminPlaceText | None
    address: str = Field(..., min_length=3, max_length=300)
    point: GeoPoint
    opening_hours: AdminPlaceWeeklyHours | None = Field(
        ..., description="Required for venues, null for nature places."
    )
    hours_exceptions: list[AdminPlaceHoursException]
    access: AdminPlaceAccess | None = Field(
        ..., description="Required for nature places, null for venues."
    )
    how_to_get: AdminPlaceText | None
    tips: AdminPlaceText | None
    photos: list[AdminPlacePhotoInput] = Field(
        ...,
        max_length=10,
        description="Order = position; the first is the cover; at most 10 (Decision D-13).",
    )
    category_ids: list[UUID]
    confirm_checked: bool = Field(
        ..., description="Set checked_at to today although nothing in hours or access changed."
    )

    def to_command(self) -> UpsertPlaceCommand:
        hours = self.opening_hours
        access = self.access
        return UpsertPlaceCommand(
            city_id=self.city_id,
            district_id=self.district_id,
            kind=self.kind,
            subtype=self.subtype,
            names=self.names.model_dump(),
            short_description=_text_map(self.short_description),
            description=_text_map(self.description),
            address=self.address,
            lat=self.point.lat,
            lng=self.point.lng,
            opening_hours=(
                None
                if hours is None
                else WeeklyHoursDto(
                    days=tuple(
                        tuple(TimeIntervalDto(i.opens, i.closes) for i in day)
                        for day in (
                            hours.monday,
                            hours.tuesday,
                            hours.wednesday,
                            hours.thursday,
                            hours.friday,
                            hours.saturday,
                            hours.sunday,
                        )
                    )
                )
            ),
            hours_exceptions=tuple(
                AdminHoursExceptionDto(
                    on_date=item.date,
                    is_closed=item.is_closed,
                    intervals=tuple(TimeIntervalDto(i.opens, i.closes) for i in item.intervals),
                    note=_text_map(item.note),
                )
                for item in self.hours_exceptions
            ),
            access=(
                None
                if access is None
                else AdminAccessDto(
                    season_text=_text_map(access.season_text),
                    season_start=access.season_start,
                    season_end=access.season_end,
                    entry_text=_text_map(access.entry_text),
                    pass_required=access.pass_required,
                )
            ),
            how_to_get=_text_map(self.how_to_get),
            tips=_text_map(self.tips),
            photos=tuple(
                AdminPhotoInputDto(item.media_id, item.alt_text.model_dump())
                for item in self.photos
            ),
            category_ids=tuple(self.category_ids),
            confirm_checked=self.confirm_checked,
        )


class AdminPlaceUpdateRequest(AdminPlaceUpsertRequest):
    """A full replacement of a place, refused when the place changed since the form read it."""

    expected_updated_at: AwareDatetime = Field(
        ...,
        description=(
            "The `updated_at` of the place as the form read it. A different stored value means "
            "someone else saved the place meanwhile: PLACE_CHANGED (BRQ-13 S6 step 5, A26)."
        ),
    )


def _text_map(value: AdminPlaceText | None) -> dict[str, str | None] | None:
    return value.model_dump() if value is not None else None


class AdminPlaceReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(..., min_length=5, max_length=1000)
