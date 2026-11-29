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
