"""Pure rules of reverse geocoding (geo.md §2; BRQ-14 R7, A6).

The cache key holds the rounded point and the language only: no user id, session, device or IP.
"""

COORDINATE_DECIMALS = 5
REVERSE_CACHE_TTL_SECONDS = 24 * 60 * 60
NO_ADDRESS_MARKER = "none"

_ADDRESS_MIN_LENGTH = 3
_ADDRESS_MAX_LENGTH = 300


def round_coordinate(value: float) -> float:
    """The coordinate at 5 decimals; `-0.0` becomes `0.0` so one point has one key."""
    return round(value, COORDINATE_DECIMALS) + 0.0


def reverse_cache_key(lat: float, lng: float, language: str) -> str:
    """`geo:reverse:{lat}:{lng}:{language}` for an already rounded point."""
    return f"geo:reverse:{lat:.{COORDINATE_DECIMALS}f}:{lng:.{COORDINATE_DECIMALS}f}:{language}"


def usable_address(text: str | None) -> str | None:
    """The address when `Address.text` can carry it (3-300 characters), else `None`."""
    if text is None:
        return None
    cleaned = text.strip()
    if _ADDRESS_MIN_LENGTH <= len(cleaned) <= _ADDRESS_MAX_LENGTH:
        return cleaned
    return None
