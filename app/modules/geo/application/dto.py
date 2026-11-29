from dataclasses import dataclass

from app.common.integrations.geocoding import GeocodingMatch
from app.common.pagination.schemas import PaginationMeta


@dataclass(frozen=True, slots=True)
class AddressSearchPageDto:
    items: tuple[GeocodingMatch, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class ReverseGeocodeDto:
    lat: float
    lng: float
    address_text: str | None
