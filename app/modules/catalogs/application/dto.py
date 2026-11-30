from dataclasses import dataclass

from app.common.pagination.schemas import PaginationMeta
from app.modules.catalogs.domain.entities import Category, City, District


@dataclass(frozen=True, slots=True)
class CityPageDto:
    items: tuple[City, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class LanguageDto:
    """An event language: the `SpokenLanguage` code and its name in the request language."""

    code: str
    name: str


@dataclass(frozen=True, slots=True)
class LanguagePageDto:
    items: tuple[LanguageDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class DistrictPageDto:
    items: tuple[District, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class CategoryPageDto:
    items: tuple[Category, ...]
    pagination: PaginationMeta
