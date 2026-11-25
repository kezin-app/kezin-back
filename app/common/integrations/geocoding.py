"""Geocoding port with the signature of contract `geo.md` §5.1.

The vendor adapter is bound only in `app/core` (CAP-13). Requests carry no user identifier
(BRQ-14 R7).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

# min_lng, min_lat, max_lng, max_lat, as `CatalogReader.get_city_bbox` returns it.
BoundingBox = tuple[float, float, float, float]


class GeocodingMatchKind(StrEnum):
    """`GeoResultKind` of the contract."""

    ADDRESS = "address"
    STREET = "street"
    POI = "poi"
    LOCALITY = "locality"


@dataclass(frozen=True, slots=True)
class GeocodingMatch:
    """One forward-geocoding match (`GeoAddressResult` of the contract)."""

    label: str
    kind: GeocodingMatchKind
    address_text: str
    lat: float
    lng: float


def bbox_contains(bbox: BoundingBox, lat: float, lng: float) -> bool:
    min_lng, min_lat, max_lng, max_lat = bbox
    return min_lng <= lng <= max_lng and min_lat <= lat <= max_lat


class GeocodingProvider(Protocol):
    """Forward and reverse geocoding.

    `search` returns at most `limit` matches, an empty list only when nothing matches;
    `reverse` returns `None` only when no address is found. A transport failure, timeout, quota
    or provider error raises `DependencyUnavailableError("geocoding")`
    (`app.common.exceptions.base`); it is never reported as an empty result.
    """

    async def search(
        self,
        text: str,
        language: str,
        bbox: BoundingBox | None,
        limit: int,
    ) -> list[GeocodingMatch]: ...

    async def reverse(self, lat: float, lng: float, language: str) -> str | None: ...
