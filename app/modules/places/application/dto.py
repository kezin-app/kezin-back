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
