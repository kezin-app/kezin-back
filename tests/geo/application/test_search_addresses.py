import asyncio
import logging
from collections.abc import Iterator, Mapping, Sequence
from uuid import UUID, uuid4

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import BoundingBox, GeocodingMatch, GeocodingMatchKind
from app.common.localization.service import reset_locale, set_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.geo.application.use_cases.search_addresses import SearchAddressesUseCase
from app.modules.geo.domain.exceptions import (
    CityInvalidError,
    MapProviderUnavailableError,
    SearchTextInvalidError,
)

CITY_ID = uuid4()
BBOX: BoundingBox = (76.7, 43.0, 77.2, 43.4)


def _match(index: int = 0, **overrides: object) -> GeocodingMatch:
    values: dict[str, object] = {
        "label": f"Place {index}",
        "kind": GeocodingMatchKind.POI,
        "address_text": f"Place {index}, Almaty",
        "lat": 43.2,
        "lng": 76.9,
    }
    values.update(overrides)
    return GeocodingMatch(**values)  # type: ignore[arg-type]


class _Provider:
    def __init__(self, matches: list[GeocodingMatch] | None = None, *, fail: bool = False) -> None:
        self.matches = matches if matches is not None else [_match()]
        self.fail = fail
        self.calls: list[tuple[str, str, BoundingBox | None, int]] = []

    async def search(
        self, text: str, language: str, bbox: BoundingBox | None, limit: int
    ) -> list[GeocodingMatch]:
        self.calls.append((text, language, bbox, limit))
        if self.fail:
            raise DependencyUnavailableError("geocoding")
        return self.matches

    async def reverse(self, lat: float, lng: float, language: str) -> str | None:
        raise AssertionError("not used")


class _Catalogs:
    def __init__(
        self,
        *,
        cities: Sequence[UUID] = (CITY_ID,),
        bbox: BoundingBox | None = BBOX,
        fail: bool = False,
        active: bool = True,
    ) -> None:
        self.active = active
        self.cities = set(cities)
        self.bbox = bbox
        self.fail = fail

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        if self.fail:
            raise DependencyUnavailableError("catalogs")
        return {
            city_id: CatalogItemValue(id=city_id, name="City", slug="city", is_active=self.active)
            for city_id in ids
            if city_id in self.cities
        }

    async def get_default_city_id(self) -> UUID:
        if self.fail:
            raise DependencyUnavailableError("catalogs")
        return CITY_ID

    async def get_city_bbox(self, city_id: UUID) -> BoundingBox | None:
        if self.fail:
            raise DependencyUnavailableError("catalogs")
        return self.bbox


class _Cache:
    def __init__(self, *, fail: bool = False) -> None:
        self.entries: dict[str, list[GeocodingMatch]] = {}
        self.fail = fail
        self.reads: list[str] = []
        self.writes: list[tuple[str, int]] = []

    async def get_search(self, key: str) -> list[GeocodingMatch] | None:
        self.reads.append(key)
        if self.fail:
            raise DependencyUnavailableError("redis")
        return self.entries.get(key)

    async def put_search(self, key: str, matches: list[GeocodingMatch], ttl_seconds: int) -> None:
        if self.fail:
            raise DependencyUnavailableError("redis")
        self.writes.append((key, ttl_seconds))
        self.entries[key] = matches


def _use_case(
    provider: _Provider, catalogs: _Catalogs | None = None, cache: _Cache | None = None
) -> SearchAddressesUseCase:
    return SearchAddressesUseCase(provider, catalogs or _Catalogs(), cache or _Cache())


def _search(
    use_case: SearchAddressesUseCase,
    *,
    text: str = "Abay",
    city_id: UUID | None = None,
    page_number: int = 1,
    limit: int = 20,
    sort_key: str = "relevance",
):
    return asyncio.run(
        use_case.execute(
            text=text,
            city_id=city_id,
            page_number=page_number,
            limit=limit,
            sort_key=sort_key,
        )
    )


@pytest.fixture(autouse=True)
def _kazakh_locale() -> Iterator[None]:
    token = set_locale("kk")
    yield
    reset_locale(token)


def test_a_match_is_returned_and_cached_for_24_hours() -> None:
    provider, cache = _Provider(), _Cache()

    page = _search(_use_case(provider, cache=cache))

    assert page.items == (_match(),)
    assert page.pagination.total_items == 1
    assert [ttl for _, ttl in cache.writes] == [86400]


def test_the_provider_gets_only_the_text_language_bbox_and_10_as_limit() -> None:
    provider = _Provider()

    _search(_use_case(provider), text="  Abay   Avenue ", limit=3)

    assert provider.calls == [("Abay Avenue", "kk", BBOX, 10)]


def test_no_match_is_an_empty_page() -> None:
    page = _search(_use_case(_Provider([])))

    assert page.items == ()
    assert page.pagination.total_items == 0
    assert page.pagination.has_next is False


def test_the_page_is_sliced_to_the_requested_limit() -> None:
    provider = _Provider([_match(index) for index in range(10)])

    page = _search(_use_case(provider), limit=4)

    assert [match.label for match in page.items] == [f"Place {index}" for index in range(4)]
    assert page.pagination.limit == 4
    assert page.pagination.total_items == 10
    assert page.pagination.has_next is True


def test_the_limit_is_capped_at_10() -> None:
    provider = _Provider([_match(index) for index in range(12)])

    page = _search(_use_case(provider), limit=100)

    assert len(page.items) == 10
    assert page.pagination.limit == 10


def test_a_page_above_1_is_empty_and_touches_neither_cache_nor_provider() -> None:
    provider, cache = _Provider(), _Cache()

    page = _search(_use_case(provider, cache=cache), page_number=2)

    assert page.items == ()
    assert (page.pagination.page, page.pagination.total_items) == (2, 0)
    assert page.pagination.has_previous is True
    assert provider.calls == [] and cache.reads == []


def test_a_repeat_search_is_served_from_the_cache() -> None:
    provider, cache = _Provider(), _Cache()
    use_case = _use_case(provider, cache=cache)

    first = _search(use_case, text="Abay")
    second = _search(use_case, text="  ABAY ")

    assert second == first
    assert len(provider.calls) == 1


def test_a_cache_failure_goes_to_the_provider_and_is_logged_without_the_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = _Provider()

    with caplog.at_level(logging.WARNING):
        page = _search(_use_case(provider, cache=_Cache(fail=True)), text="Secret Street")

    assert page.items == (_match(),)
    assert "geo_cache_unavailable" in caplog.text
    assert "Secret" not in caplog.text and "secret" not in caplog.text


def test_a_provider_failure_is_map_provider_unavailable_and_is_not_cached() -> None:
    cache = _Cache()

    with pytest.raises(MapProviderUnavailableError):
        _search(_use_case(_Provider(fail=True), cache=cache))

    assert cache.writes == []


def test_a_matching_city_id_sends_its_bbox() -> None:
    provider = _Provider()

    _search(_use_case(provider), city_id=CITY_ID)

    assert provider.calls[0][2] == BBOX


def test_an_unknown_city_id_is_city_invalid_even_on_a_later_page() -> None:
    use_case = _use_case(_Provider())

    with pytest.raises(CityInvalidError):
        _search(use_case, city_id=uuid4())
    with pytest.raises(CityInvalidError):
        _search(use_case, city_id=uuid4(), page_number=3)


def test_a_catalog_failure_on_an_explicit_city_fails_closed() -> None:
    provider = _Provider()

    with pytest.raises(DependencyUnavailableError):
        _search(_use_case(provider, _Catalogs(fail=True)), city_id=CITY_ID)

    assert provider.calls == []


def test_without_a_city_id_a_catalog_failure_runs_the_search_unbiased() -> None:
    provider = _Provider()

    page = _search(_use_case(provider, _Catalogs(fail=True)))

    assert page.items == (_match(),)
    assert provider.calls[0][2] is None


def test_a_city_without_a_bbox_runs_unbiased_under_the_unbiased_cache_key() -> None:
    provider, cache = _Provider(), _Cache()
    catalogs = _Catalogs(bbox=None)

    _search(_use_case(provider, catalogs, cache))
    _search(_use_case(provider, _Catalogs(fail=True), cache))

    assert provider.calls[0][2] is None
    assert len(provider.calls) == 1


def test_the_biased_and_unbiased_searches_do_not_share_a_cache_entry() -> None:
    provider, cache = _Provider(), _Cache()

    _search(_use_case(provider, _Catalogs(), cache))
    _search(_use_case(provider, _Catalogs(fail=True), cache))

    assert len(provider.calls) == 2


def test_an_unusable_provider_match_is_dropped() -> None:
    provider = _Provider([_match(address_text="ab"), _match(1)])

    page = _search(_use_case(provider))

    assert [match.label for match in page.items] == ["Place 1"]


@pytest.mark.parametrize("text", ["a", " a ", "   ", "x" * 201])
def test_a_text_outside_2_to_200_characters_once_trimmed_is_refused(text: str) -> None:
    with pytest.raises(SearchTextInvalidError):
        _search(_use_case(_Provider()), text=text)


def test_another_sort_key_is_refused() -> None:
    with pytest.raises(InvalidSortKeyError):
        _search(_use_case(_Provider()), sort_key="created_at")


def test_an_explicit_city_without_a_bbox_runs_unbiased_under_the_unbiased_cache_key() -> None:
    provider, cache = _Provider(), _Cache()

    _search(_use_case(provider, _Catalogs(bbox=None), cache), city_id=CITY_ID)
    _search(_use_case(provider, _Catalogs(fail=True), cache))

    assert provider.calls[0][2] is None
    assert len(provider.calls) == 1


def test_an_inactive_city_is_city_invalid() -> None:
    with pytest.raises(CityInvalidError):
        _search(_use_case(_Provider(), _Catalogs(active=False)), city_id=CITY_ID)


def test_an_unusable_cached_entry_is_a_miss() -> None:
    provider, cache = _Provider(), _Cache()
    use_case = _use_case(provider, cache=cache)
    _search(use_case)
    (key,) = cache.entries
    cache.entries[key] = [_match(address_text="ab")]

    page = _search(use_case)

    assert page.items == (_match(),)
    assert len(provider.calls) == 2
