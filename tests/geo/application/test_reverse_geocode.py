import asyncio
from collections.abc import Iterator

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import BoundingBox, GeocodingMatch
from app.common.localization.service import reset_locale, set_locale
from app.modules.geo.application.use_cases.reverse_geocode import ReverseGeocodeUseCase
from app.modules.geo.domain.exceptions import MapProviderUnavailableError
from app.modules.geo.domain.interfaces.stores import ReverseCacheEntry


class _Provider:
    def __init__(self, address: str | None = "Abay 44, Almaty", *, fail: bool = False) -> None:
        self.address = address
        self.fail = fail
        self.calls: list[tuple[float, float, str]] = []

    async def search(
        self, text: str, language: str, bbox: BoundingBox | None, limit: int
    ) -> list[GeocodingMatch]:
        raise AssertionError("not used")

    async def reverse(self, lat: float, lng: float, language: str) -> str | None:
        self.calls.append((lat, lng, language))
        if self.fail:
            raise DependencyUnavailableError("geocoding")
        return self.address


class _Cache:
    def __init__(self, *, fail: bool = False) -> None:
        self.entries: dict[str, ReverseCacheEntry] = {}
        self.fail = fail
        self.writes: list[tuple[str, int]] = []

    async def get_search(self, key: str) -> list[GeocodingMatch] | None:
        raise AssertionError("not used")

    async def put_search(self, key: str, matches: list[GeocodingMatch], ttl_seconds: int) -> None:
        raise AssertionError("not used")

    async def get_reverse(self, key: str) -> ReverseCacheEntry | None:
        if self.fail:
            raise DependencyUnavailableError("redis")
        return self.entries.get(key)

    async def put_reverse(self, key: str, entry: ReverseCacheEntry, ttl_seconds: int) -> None:
        if self.fail:
            raise DependencyUnavailableError("redis")
        self.writes.append((key, ttl_seconds))
        self.entries[key] = entry


@pytest.fixture(autouse=True)
def _english_locale() -> Iterator[None]:
    token = set_locale("en")
    yield
    reset_locale(token)


def _reverse(use_case: ReverseGeocodeUseCase, lat: float = 43.2381049, lng: float = 76.9452049):
    return asyncio.run(use_case.execute(lat=lat, lng=lng))


def test_an_address_is_returned_for_the_rounded_point_and_cached_for_a_day() -> None:
    provider, cache = _Provider(), _Cache()

    result = _reverse(ReverseGeocodeUseCase(provider, cache))

    assert (result.lat, result.lng, result.address_text) == (43.2381, 76.9452, "Abay 44, Almaty")
    assert provider.calls == [(43.2381, 76.9452, "en")]
    assert cache.writes == [("geo:reverse:43.23810:76.94520:en", 86400)]


def test_a_repeat_or_equal_rounded_pin_is_served_from_the_cache() -> None:
    provider, cache = _Provider(), _Cache()
    use_case = ReverseGeocodeUseCase(provider, cache)

    _reverse(use_case, 43.238101, 76.945201)
    second = _reverse(use_case, 43.238103, 76.945198)

    assert second.address_text == "Abay 44, Almaty"
    assert len(provider.calls) == 1


def test_no_address_is_null_and_cached_as_such() -> None:
    provider, cache = _Provider(address=None), _Cache()
    use_case = ReverseGeocodeUseCase(provider, cache)

    first = _reverse(use_case)
    second = _reverse(use_case)

    assert first.address_text is None and second.address_text is None
    assert len(provider.calls) == 1
    assert list(cache.entries.values()) == [ReverseCacheEntry(address_text=None)]


def test_a_too_short_address_is_null() -> None:
    assert _reverse(ReverseGeocodeUseCase(_Provider(address="ab"), _Cache())).address_text is None


def test_a_cache_failure_goes_on_to_the_provider(caplog: pytest.LogCaptureFixture) -> None:
    provider = _Provider()

    result = _reverse(ReverseGeocodeUseCase(provider, _Cache(fail=True)))

    assert result.address_text == "Abay 44, Almaty"
    assert len(provider.calls) == 1
    assert "geo_cache_unavailable" in caplog.text
    assert "43.2381" not in caplog.text


def test_a_provider_failure_is_503_and_never_cached() -> None:
    cache = _Cache()

    with pytest.raises(MapProviderUnavailableError):
        _reverse(ReverseGeocodeUseCase(_Provider(fail=True), cache))

    assert cache.entries == {}


def test_an_unusable_cached_address_is_a_miss() -> None:
    provider, cache = _Provider(), _Cache()
    cache.entries["geo:reverse:43.23810:76.94520:en"] = ReverseCacheEntry(address_text="x")

    result = _reverse(ReverseGeocodeUseCase(provider, cache))

    assert result.address_text == "Abay 44, Almaty"
    assert len(provider.calls) == 1
