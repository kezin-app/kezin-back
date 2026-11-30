from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class City:
    """An active city with its name in the request language and its map centre."""

    id: UUID
    slug: str
    name: str
    is_default: bool
    center_lat: float
    center_lng: float


@dataclass(frozen=True, slots=True)
class District:
    """An active district with its name in the request language and its centre; the boundary
    never leaves the repository."""

    id: UUID
    city_id: UUID
    slug: str
    name: str
    center_lat: float
    center_lng: float


@dataclass(frozen=True, slots=True)
class Category:
    """An active event category with its name in the request language."""

    id: UUID
    slug: str
    name: str
    position: int
