"""Pure rules of address search (geo.md §2, D-30; BRQ-14 R7).

The cache key is a hash of the normalized text, the language and the city: no user id, session,
device or IP enters it.
"""

import hashlib
from uuid import UUID

from app.common.integrations.geocoding import GeocodingMatch

SEARCH_TEXT_MIN_LENGTH = 2
SEARCH_TEXT_MAX_LENGTH = 200
# The provider is always asked for this many matches; the response is sliced to the request.
MAX_RESULTS = 10
SORT_KEY_RELEVANCE = "relevance"
SORT_KEYS: tuple[str, ...] = (SORT_KEY_RELEVANCE,)
SEARCH_CACHE_TTL_SECONDS = 24 * 60 * 60
NO_CITY_PART = "none"

_LABEL_MAX_LENGTH = 300
_ADDRESS_MIN_LENGTH = 3
_ADDRESS_MAX_LENGTH = 300


def clean_search_text(text: str) -> str:
    """The text with outer whitespace removed and inner runs collapsed to one space."""
    return " ".join(text.split())


def is_valid_search_text(cleaned_text: str) -> bool:
    return SEARCH_TEXT_MIN_LENGTH <= len(cleaned_text) <= SEARCH_TEXT_MAX_LENGTH


def effective_limit(limit: int) -> int:
    return max(1, min(limit, MAX_RESULTS))


def search_cache_key(cleaned_text: str, language: str, bbox_city_id: UUID | None) -> str:
    """`geo:search:{sha256(normalized_text|language|city)}`; `bbox_city_id` is the city whose
    bbox was used, `None` for an unbiased search."""
    city_part = NO_CITY_PART if bbox_city_id is None else str(bbox_city_id)
    material = "|".join((cleaned_text.casefold(), language, city_part))
    return f"geo:search:{hashlib.sha256(material.encode('utf-8')).hexdigest()}"


def is_usable_match(match: GeocodingMatch) -> bool:
    """A match the response schema can carry (`GeoAddressResult`, `Address`)."""
    return (
        1 <= len(match.label) <= _LABEL_MAX_LENGTH
        and _ADDRESS_MIN_LENGTH <= len(match.address_text) <= _ADDRESS_MAX_LENGTH
        and -90 <= match.lat <= 90
        and -180 <= match.lng <= 180
    )
