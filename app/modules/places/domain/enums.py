from enum import StrEnum


class PlaceKind(StrEnum):
    NATURE = "nature"
    VENUE = "venue"


class PlaceSubtype(StrEnum):
    MOUNTAIN = "mountain"
    TRAIL = "trail"
    PARK = "park"
    LAKE = "lake"
    CAFE = "cafe"
    ANTICAFE = "anticafe"
    SPORTS_HALL = "sports_hall"
    STUDIO = "studio"
    OTHER = "other"


class PlaceState(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
