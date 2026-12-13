import pytest

from app.modules.geo.domain.rules.rate_limit import (
    GEO_REQUEST_LIMIT,
    geo_rate_limit_key,
    geo_staff_rate_limit_key,
)
from app.modules.geo.domain.rules.reverse_geocode import (
    reverse_cache_key,
    round_coordinate,
    usable_address,
)


def test_a_coordinate_is_rounded_to_five_decimals() -> None:
    assert round_coordinate(43.2381049) == 43.2381
    assert round_coordinate(76.945249) == 76.94525


def test_negative_zero_is_the_same_point_as_zero() -> None:
    assert reverse_cache_key(round_coordinate(-0.000001), 1.0, "en") == reverse_cache_key(
        0.0, 1.0, "en"
    )


def test_the_key_holds_the_rounded_point_and_the_language_only() -> None:
    assert reverse_cache_key(43.2381, 76.94525, "kk") == "geo:reverse:43.23810:76.94525:kk"


def test_points_equal_at_five_decimals_share_a_key() -> None:
    first = reverse_cache_key(round_coordinate(43.238101), round_coordinate(76.945249), "en")
    second = reverse_cache_key(round_coordinate(43.238103), round_coordinate(76.945251), "en")
    assert first == second


@pytest.mark.parametrize(("text", "expected"), [("Abay 44", "Abay 44"), ("  Abay  ", "Abay")])
def test_a_usable_address_is_trimmed(text: str, expected: str) -> None:
    assert usable_address(text) == expected


@pytest.mark.parametrize("text", [None, "", "ab", "  a ", "x" * 301])
def test_an_unusable_address_is_none(text: str | None) -> None:
    assert usable_address(text) is None


def test_the_limit_key_holds_the_given_digest_only() -> None:
    assert geo_rate_limit_key("abc") == "ratelimit:geo:user:abc"
    assert GEO_REQUEST_LIMIT == 30


def test_the_staff_limit_has_its_own_counter() -> None:
    assert geo_staff_rate_limit_key("abc") == "ratelimit:geo:staff:abc"
