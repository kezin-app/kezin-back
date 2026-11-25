import logging
import math
from dataclasses import dataclass

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import (
    BoundingBox,
    GeocodingMatch,
    GeocodingMatchKind,
    bbox_contains,
)
from app.common.localization.service import DEFAULT_LOCALE

logger = logging.getLogger(__name__)

ALMATY_BBOX: BoundingBox = (76.742048, 43.032843, 77.166726, 43.403766)


@dataclass(frozen=True, slots=True)
class _Place:
    kind: GeocodingMatchKind
    lat: float
    lng: float
    labels: dict[str, str]
    addresses: dict[str, str]

    def label(self, language: str) -> str:
        return self.labels.get(language, self.labels[DEFAULT_LOCALE])

    def address(self, language: str) -> str:
        return self.addresses.get(language, self.addresses[DEFAULT_LOCALE])

    def match(self, language: str) -> GeocodingMatch:
        return GeocodingMatch(
            label=self.label(language),
            kind=self.kind,
            address_text=self.address(language),
            lat=self.lat,
            lng=self.lng,
        )


# A fixed, ordered gazetteer: the fake answers the same way for the same input.
_PLACES: tuple[_Place, ...] = (
    _Place(
        kind=GeocodingMatchKind.POI,
        lat=43.2381,
        lng=76.9452,
        labels={"ru": "Площадь Республики", "kk": "Республика алаңы", "en": "Republic Square"},
        addresses={
            "ru": "Площадь Республики, Алматы",
            "kk": "Республика алаңы, Алматы",
            "en": "Republic Square, Almaty",
        },
    ),
    _Place(
        kind=GeocodingMatchKind.STREET,
        lat=43.2617,
        lng=76.9437,
        labels={"ru": "улица Жибек Жолы", "kk": "Жібек Жолы көшесі", "en": "Zhibek Zholy Street"},
        addresses={
            "ru": "улица Жибек Жолы, Алматы",
            "kk": "Жібек Жолы көшесі, Алматы",
            "en": "Zhibek Zholy Street, Almaty",
        },
    ),
    _Place(
        kind=GeocodingMatchKind.ADDRESS,
        lat=43.2402,
        lng=76.9286,
        labels={"ru": "проспект Абая, 44", "kk": "Абай даңғылы, 44", "en": "44 Abay Avenue"},
        addresses={
            "ru": "проспект Абая, 44, Алматы",
            "kk": "Абай даңғылы, 44, Алматы",
            "en": "44 Abay Avenue, Almaty",
        },
    ),
    _Place(
        kind=GeocodingMatchKind.POI,
        lat=43.2587,
        lng=76.9532,
        labels={
            "ru": "Парк 28 панфиловцев",
            "kk": "28 панфиловшылар саябағы",
            "en": "Panfilov Park",
        },
        addresses={
            "ru": "улица Гоголя, Алматы",
            "kk": "Гоголь көшесі, Алматы",
            "en": "Gogol Street, Almaty",
        },
    ),
    _Place(
        kind=GeocodingMatchKind.POI,
        lat=43.2331,
        lng=76.9756,
        labels={"ru": "Кок-Тобе", "kk": "Көктөбе", "en": "Kok-Tobe"},
        addresses={
            "ru": "улица Омарова, Алматы",
            "kk": "Омаров көшесі, Алматы",
            "en": "Omarov Street, Almaty",
        },
    ),
    _Place(
        kind=GeocodingMatchKind.POI,
        lat=43.1575,
        lng=77.0590,
        labels={"ru": "Медеу", "kk": "Медеу", "en": "Medeu"},
        addresses={
            "ru": "Медеуский район, Алматы",
            "kk": "Медеу ауданы, Алматы",
            "en": "Medeu District, Almaty",
        },
    ),
    _Place(
        kind=GeocodingMatchKind.LOCALITY,
        lat=43.2380,
        lng=76.9450,
        labels={"ru": "Алматы", "kk": "Алматы", "en": "Almaty"},
        addresses={
            "ru": "Алматы, Казахстан",
            "kk": "Алматы, Қазақстан",
            "en": "Almaty, Kazakhstan",
        },
    ),
)


def _mentions(place: _Place, needle: str) -> bool:
    return any(
        needle in name.casefold() for name in (*place.labels.values(), *place.addresses.values())
    )


def _distance_squared(place: _Place, lat: float, lng: float) -> float:
    # Equirectangular approximation; good enough to pick the nearest fixture inside one city.
    lng_scale = math.cos(math.radians(lat))
    return (place.lat - lat) ** 2 + ((place.lng - lng) * lng_scale) ** 2


class FakeGeocodingProvider:
    """Development and test stand-in for the geocoding vendor: a fixed Almaty gazetteer.

    `search` returns, in fixed order, the places whose name or address in any language contains
    the text (case-insensitive), inside the bbox and at most `limit`; no match is an empty list.
    `reverse` names the nearest place inside `ALMATY_BBOX` (the bbox of `seed/catalogs/city.json`,
    min_lng, min_lat, max_lng, max_lat) and answers `None` outside it.
    Only the query length is logged, never the text or the coordinates (BRQ-14 R7, R8).
    `fail=True` (tests only) simulates an outage: every call raises the port's failure.
    """

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail

    async def search(
        self,
        text: str,
        language: str,
        bbox: BoundingBox | None,
        limit: int,
    ) -> list[GeocodingMatch]:
        if self._fail:
            raise DependencyUnavailableError("geocoding")
        needle = text.strip().casefold()
        places = [
            place
            for place in _PLACES
            if needle
            and _mentions(place, needle)
            and (bbox is None or bbox_contains(bbox, place.lat, place.lng))
        ]
        matches = [place.match(language) for place in places[: max(limit, 0)]]
        logger.info(
            "fake_geocoding_search query_length=%d language=%s bbox=%s limit=%d match_count=%d",
            len(text),
            language,
            "set" if bbox is not None else "none",
            limit,
            len(matches),
        )
        return matches

    async def reverse(self, lat: float, lng: float, language: str) -> str | None:
        if self._fail:
            raise DependencyUnavailableError("geocoding")
        address: str | None = None
        if bbox_contains(ALMATY_BBOX, lat, lng):
            nearest = min(_PLACES, key=lambda place: _distance_squared(place, lat, lng))
            address = nearest.address(language)
        logger.info(
            "fake_geocoding_reverse language=%s found=%s",
            language,
            "yes" if address is not None else "no",
        )
        return address
