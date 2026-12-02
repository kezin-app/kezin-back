from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.media import MediaImageValue
from app.common.pagination.schemas import BaseListRequest, PaginationMeta, SortingMethod


@dataclass(frozen=True, slots=True)
class ListPlacesQuery:
    """The validated inputs of `places_list_places`. `sorting_method` is None when the client did
    not send one: each sort key then has its natural direction."""

    request: BaseListRequest
    sorting_method: SortingMethod | None
    city_id: UUID | None
    kind: str | None
    category_id: UUID | None
    q: str | None
    near_lat: float | None
    near_lng: float | None
    on_date: date | None
    start_at: datetime | None
    end_at: datetime | None


@dataclass(frozen=True, slots=True)
class TimeIntervalDto:
    opens: str
    closes: str


@dataclass(frozen=True, slots=True)
class DayHoursDto:
    on_date: date
    is_closed: bool
    intervals: tuple[TimeIntervalDto, ...]
    is_exception: bool
    note: str | None


@dataclass(frozen=True, slots=True)
class AccessRuleDto:
    season_text: str | None
    season_start: str | None
    season_end: str | None
    entry_text: str | None
    pass_required: bool


@dataclass(frozen=True, slots=True)
class AddressDto:
    text: str
    lat: float
    lng: float


@dataclass(frozen=True, slots=True)
class PlaceCardDto:
    place_id: UUID
    name: str
    kind: str
    subtype: str
    kind_label: str
    cover: MediaImageValue | None
    city: CatalogItemValue
    district: CatalogItemValue | None
    address: AddressDto
    short_description: str | None
    hours_on_date: DayHoursDto | None
    access: AccessRuleDto | None
    availability: str | None
    checked_at: date | None
    upcoming_events_count: int


@dataclass(frozen=True, slots=True)
class PlaceCardPageDto:
    items: tuple[PlaceCardDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class WeeklyHoursDto:
    """Seven weekday lists, Monday first; an empty list is a closed weekday."""

    days: tuple[tuple[TimeIntervalDto, ...], ...]


@dataclass(frozen=True, slots=True)
class HoursExceptionDto:
    on_date: date
    is_closed: bool
    intervals: tuple[TimeIntervalDto, ...]
    note: str | None


@dataclass(frozen=True, slots=True)
class PlaceDetailDto:
    card: PlaceCardDto
    photos: tuple[MediaImageValue, ...]
    description: str | None
    weekly_hours: WeeklyHoursDto | None
    hours_exceptions: tuple[HoursExceptionDto, ...]
    how_to_get: str | None
    tips: str | None
    categories: tuple[CatalogItemValue, ...]
    state: str


@dataclass(frozen=True, slots=True)
class GetPlaceQuery:
    place_id: UUID
    on_date: date | None
    start_at: datetime | None
    end_at: datetime | None
    is_signed_in: bool


@dataclass(frozen=True, slots=True)
class ListAdminPlacesQuery:
    """The validated inputs of `admin_places_list_places`."""

    request: BaseListRequest
    q: str | None
    city_id: UUID | None
    district_id: UUID | None
    category_id: UUID | None
    kind: str | None
    state: str | None
    not_checked_90_days: bool | None


@dataclass(frozen=True, slots=True)
class AdminPlaceListItemDto:
    place_id: UUID
    name: str
    kind: str
    subtype: str
    district: CatalogItemValue | None
    state: str
    cover: MediaImageValue | None
    checked_at: date | None
    not_checked_90_days: bool
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AdminPlaceListPageDto:
    items: tuple[AdminPlaceListItemDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class AdminStaffRefDto:
    user_id: UUID
    display_name: str


@dataclass(frozen=True, slots=True)
class AdminPlacePhotoDto:
    image: MediaImageValue
    alt_text: Mapping[str, str | None]


@dataclass(frozen=True, slots=True)
class AdminHoursExceptionDto:
    on_date: date
    is_closed: bool
    intervals: tuple[TimeIntervalDto, ...]
    note: Mapping[str, str | None] | None


@dataclass(frozen=True, slots=True)
class AdminAccessDto:
    season_text: Mapping[str, str | None] | None
    season_start: str | None
    season_end: str | None
    entry_text: Mapping[str, str | None] | None
    pass_required: bool


@dataclass(frozen=True, slots=True)
class AdminPlaceDto:
    """Every curated field of one place, texts as `{ru, kk, en}` maps (kk and en may be null)."""

    place_id: UUID
    state: str
    city: CatalogItemValue
    district: CatalogItemValue | None
    kind: str
    subtype: str
    names: Mapping[str, str]
    short_description: Mapping[str, str | None] | None
    description: Mapping[str, str | None] | None
    address: str
    lat: float
    lng: float
    opening_hours: WeeklyHoursDto | None  # 24 hours is stored and shown as equal 00:00 values
    hours_exceptions: tuple[AdminHoursExceptionDto, ...]
    access: AdminAccessDto | None
    how_to_get: Mapping[str, str | None] | None
    tips: Mapping[str, str | None] | None
    photos: tuple[AdminPlacePhotoDto, ...]
    categories: tuple[CatalogItemValue, ...]
    checked_at: date | None
    not_checked_90_days: bool
    upcoming_events_count: int
    archived_at: datetime | None
    created_by: AdminStaffRefDto | None
    updated_by: AdminStaffRefDto | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AdminPhotoInputDto:
    media_id: UUID
    alt_text: Mapping[str, str | None]


@dataclass(frozen=True, slots=True)
class UpsertPlaceCommand:
    """The body of `admin_places_create_place` and `admin_places_update_place`."""

    city_id: UUID
    district_id: UUID | None
    kind: str
    subtype: str
    names: Mapping[str, str]
    short_description: Mapping[str, str | None] | None
    description: Mapping[str, str | None] | None
    address: str
    lat: float
    lng: float
    opening_hours: WeeklyHoursDto | None
    hours_exceptions: tuple[AdminHoursExceptionDto, ...]
    access: AdminAccessDto | None
    how_to_get: Mapping[str, str | None] | None
    tips: Mapping[str, str | None] | None
    photos: tuple[AdminPhotoInputDto, ...]
    category_ids: tuple[UUID, ...]
    confirm_checked: bool
