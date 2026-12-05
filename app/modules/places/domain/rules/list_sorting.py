"""Sort keys of `places_list_places` and the approximate near point (Decision D-13)."""

POPULARITY_SORT_KEY = "popularity"
DISTANCE_SORT_KEY = "distance"
NAME_SORT_KEY = "name"
PLACE_SORT_KEYS = (POPULARITY_SORT_KEY, DISTANCE_SORT_KEY, NAME_SORT_KEY)

_NEAR_DECIMALS = 2


def round_near_point(lat: float, lng: float) -> tuple[float, float]:
    """The point used for ordering: 2 decimals (about 1 km), never stored or logged."""
    return round(lat, _NEAR_DECIMALS), round(lng, _NEAR_DECIMALS)
