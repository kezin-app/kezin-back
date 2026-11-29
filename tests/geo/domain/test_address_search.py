from uuid import uuid4

import pytest

from app.common.integrations.geocoding import GeocodingMatch, GeocodingMatchKind
from app.modules.geo.domain.rules.address_search import (
    MAX_RESULTS,
    clean_search_text,
    effective_limit,
    is_usable_match,
    is_valid_search_text,
    search_cache_key,
)

CITY = uuid4()


def _match(**overrides: object) -> GeocodingMatch:
    values: dict[str, object] = {
        "label": "Republic Square",
        "kind": GeocodingMatchKind.POI,
        "address_text": "Republic Square, Almaty",
        "lat": 43.2381,
        "lng": 76.9452,
    }
    values.update(overrides)
    return GeocodingMatch(**values)  # type: ignore[arg-type]


def test_whitespace_is_trimmed_and_collapsed() -> None:
    assert clean_search_text("  Abay \t  Avenue\n44 ") == "Abay Avenue 44"


@pytest.mark.parametrize(
    ("text", "valid"),
    [("a", False), ("ab", True), ("a" * 200, True), ("a" * 201, False), ("", False)],
)
def test_the_cleaned_text_has_2_to_200_characters(text: str, valid: bool) -> None:
    assert is_valid_search_text(text) is valid


@pytest.mark.parametrize(
    ("limit", "expected"), [(1, 1), (5, 5), (10, 10), (11, MAX_RESULTS), (100, MAX_RESULTS)]
)
def test_the_limit_is_capped_at_10(limit: int, expected: int) -> None:
    assert effective_limit(limit) == expected


def test_the_cache_key_ignores_case_and_spacing() -> None:
    assert search_cache_key("Abay avenue", "ru", CITY) == search_cache_key(
        "ABAY AVENUE", "ru", CITY
    )


def test_the_cache_key_depends_on_language_and_city() -> None:
    base = search_cache_key("abay", "ru", CITY)

    assert search_cache_key("abay", "kk", CITY) != base
    assert search_cache_key("abay", "ru", uuid4()) != base
    assert search_cache_key("abay", "ru", None) != base


def test_the_cache_key_is_a_hash_that_does_not_show_the_text() -> None:
    key = search_cache_key("secret street", "ru", CITY)

    assert key.startswith("geo:search:")
    assert "secret" not in key
    assert len(key) == len("geo:search:") + 64


@pytest.mark.parametrize(
    "overrides",
    [
        {"label": ""},
        {"label": "x" * 301},
        {"address_text": "ab"},
        {"address_text": "x" * 301},
        {"lat": 91.0},
        {"lng": -181.0},
    ],
)
def test_a_match_the_response_cannot_carry_is_not_usable(overrides: dict[str, object]) -> None:
    assert is_usable_match(_match(**overrides)) is False


def test_a_regular_match_is_usable() -> None:
    assert is_usable_match(_match()) is True
