from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.pagination.schemas import PaginationMeta
from app.common.responses.address import GeoPoint
from app.modules.catalogs.application.dto import (
    CategoryPageDto,
    CityPageDto,
    DistrictPageDto,
    LanguageDto,
    LanguagePageDto,
)
from app.modules.catalogs.domain.entities import Category, City, District

# Contract schemas of catalogs.yaml; class names match the component names.

SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class CatalogCity(BaseModel):
    """A city where Kezin runs; the pilot has only Almaty (BRQ-03 4.3, BRQ-14 A8)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=SLUG_PATTERN,
        description="URL segment of the web Feed (`/{lang}/{city}`), e.g. `almaty`.",
    )
    name: str = Field(
        ..., min_length=1, max_length=80, description="Localized for Accept-Language."
    )
    is_default: bool = Field(
        ..., description="True for the default city of guests and new users (Almaty)."
    )
    center: GeoPoint

    @classmethod
    def from_entity(cls, city: City) -> CatalogCity:
        return cls(
            id=city.id,
            slug=city.slug,
            name=city.name,
            is_default=city.is_default,
            center=GeoPoint(lat=city.center_lat, lng=city.center_lng),
        )


class CatalogCityPageResponse(BaseModel):
    """Page of cities."""

    model_config = ConfigDict(extra="forbid")

    items: list[CatalogCity]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: CityPageDto) -> CatalogCityPageResponse:
        return cls(
            items=[CatalogCity.from_entity(city) for city in dto.items],
            pagination=dto.pagination,
        )


class CatalogLanguage(BaseModel):
    """A language an event is held in (BRQ-03 S3)."""

    model_config = ConfigDict(extra="forbid")

    code: Literal["ru", "kk", "en", "other"]
    name: str = Field(
        ...,
        min_length=1,
        max_length=40,
        description="Localized name of the language for Accept-Language.",
    )

    @classmethod
    def from_dto(cls, dto: LanguageDto) -> CatalogLanguage:
        return cls(code=dto.code, name=dto.name)  # type: ignore[arg-type]


class CatalogLanguagePageResponse(BaseModel):
    """Page of languages."""

    model_config = ConfigDict(extra="forbid")

    items: list[CatalogLanguage]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: LanguagePageDto) -> CatalogLanguagePageResponse:
        return cls(
            items=[CatalogLanguage.from_dto(language) for language in dto.items],
            pagination=dto.pagination,
        )


class CatalogDistrict(BaseModel):
    """A district of a city; the polygon stays server-side (Decision Q-DISTRICT)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    city_id: UUID
    slug: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=SLUG_PATTERN,
        description="URL segment of web district pages (`/{lang}/{city}/{category}/{district}`).",
    )
    name: str = Field(
        ..., min_length=1, max_length=80, description="Localized for Accept-Language."
    )
    center: GeoPoint

    @classmethod
    def from_entity(cls, district: District) -> CatalogDistrict:
        return cls(
            id=district.id,
            city_id=district.city_id,
            slug=district.slug,
            name=district.name,
            center=GeoPoint(lat=district.center_lat, lng=district.center_lng),
        )


class CatalogDistrictPageResponse(BaseModel):
    """Page of districts."""

    model_config = ConfigDict(extra="forbid")

    items: list[CatalogDistrict]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: DistrictPageDto) -> CatalogDistrictPageResponse:
        return cls(
            items=[CatalogDistrict.from_entity(district) for district in dto.items],
            pagination=dto.pagination,
        )


class CatalogCategory(BaseModel):
    """An event category, also a profile interest (BRQ-02 4.7, BRQ-03 S3, BRQ-04 4.7)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=SLUG_PATTERN,
        description="Stable URL segment for web category pages (`/{lang}/{city}/{category}`).",
    )
    name: str = Field(
        ..., min_length=1, max_length=80, description="Localized for Accept-Language."
    )
    position: int = Field(..., ge=0)

    @classmethod
    def from_entity(cls, category: Category) -> CatalogCategory:
        return cls(
            id=category.id, slug=category.slug, name=category.name, position=category.position
        )


class CatalogCategoryPageResponse(BaseModel):
    """Page of categories."""

    model_config = ConfigDict(extra="forbid")

    items: list[CatalogCategory]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: CategoryPageDto) -> CatalogCategoryPageResponse:
        return cls(
            items=[CatalogCategory.from_entity(category) for category in dto.items],
            pagination=dto.pagination,
        )
