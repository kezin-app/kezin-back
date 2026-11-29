from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.common.integrations.geocoding import GeocodingMatch
from app.common.pagination.schemas import PaginationMeta
from app.common.responses.address import Address, GeoPoint
from app.modules.geo.application.dto import AddressSearchPageDto

# Contract schemas of geo.yaml (`geo_search_addresses`); class names match the component names.


class GeoResultKind(StrEnum):
    ADDRESS = "address"
    STREET = "street"
    POI = "poi"
    LOCALITY = "locality"


class GeoAddressResult(BaseModel):
    """One geocoding match from the OpenStreetMap-based provider (BRQ-14 S3.2)."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=300)
    kind: GeoResultKind
    address: Address

    @classmethod
    def from_match(cls, match: GeocodingMatch) -> GeoAddressResult:
        return cls(
            label=match.label,
            kind=GeoResultKind(match.kind.value),
            address=Address(
                text=match.address_text,
                point=GeoPoint(lat=match.lat, lng=match.lng),
            ),
        )


class GeoAddressResultPageResponse(BaseModel):
    """Page of geocoding matches."""

    model_config = ConfigDict(extra="forbid")

    items: list[GeoAddressResult]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AddressSearchPageDto) -> GeoAddressResultPageResponse:
        return cls(
            items=[GeoAddressResult.from_match(match) for match in dto.items],
            pagination=dto.pagination,
        )
