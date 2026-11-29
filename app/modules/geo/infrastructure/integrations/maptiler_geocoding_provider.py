"""MapTiler `GeocodingProvider` (geo.md §5.1, D-7, Q-GEO-1).

The outbound request carries only the search text or the point, the language, the bounding box,
the result limit and the vendor key, with a generic User-Agent. The client reads no proxy
environment, cookies or credentials and receives nothing from the incoming request, so no user
identifier, session, device, IP or phone can reach the vendor (BRQ-14 R7, AC8).

The vendor key travels in the URL as MapTiler requires, so a transport exception (whose text holds
the URL) is never logged or chained: only a failure category is logged. No retry: a retry doubles
the quota use.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote

import httpx

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import BoundingBox, GeocodingMatch, GeocodingMatchKind
from app.core.config import DEFAULT_MAPTILER_BASE_URL

logger = logging.getLogger(__name__)

# httpx logs every request at INFO with its full URL: the search text or point and the vendor key.
# None of it may reach a log (BRQ-14 R7, R8), so the vendor client's loggers stay at WARNING.
for _client_logger in ("httpx", "httpcore"):
    logging.getLogger(_client_logger).setLevel(logging.WARNING)

USER_AGENT = "kezin-geo/1"

_DEPENDENCY = "geocoding"
_TIMEOUT = httpx.Timeout(connect=3.0, read=5.0, write=5.0, pool=5.0)
_KINDS: Mapping[str, GeocodingMatchKind] = {
    "address": GeocodingMatchKind.ADDRESS,
    "street": GeocodingMatchKind.STREET,
    "poi": GeocodingMatchKind.POI,
}


class MapTilerGeocodingProvider:
    """Forward `GET {base}/geocoding/{text}.json`, reverse `GET {base}/geocoding/{lng},{lat}.json`."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEFAULT_MAPTILER_BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._transport = transport

    async def search(
        self,
        text: str,
        language: str,
        bbox: BoundingBox | None,
        limit: int,
    ) -> list[GeocodingMatch]:
        if limit < 1:
            return []
        params: dict[str, str] = {"language": language, "limit": str(min(limit, 10))}
        if bbox is not None:
            params["bbox"] = ",".join(str(value) for value in bbox)
        features = await self._features(quote(text, safe=""), params)
        matches = [match for feature in features if (match := _to_match(feature)) is not None]
        return matches[:limit]

    async def reverse(self, lat: float, lng: float, language: str) -> str | None:
        features = await self._features(f"{lng},{lat}", {"language": language, "limit": "1"})
        for feature in features:
            match = _to_match(feature)
            if match is not None:
                return match.address_text
        return None

    async def _features(self, path_part: str, params: dict[str, str]) -> list[Mapping[str, Any]]:
        url = f"{self._base_url}/geocoding/{path_part}.json"
        query = {**params, "key": self._api_key}
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=_TIMEOUT,
                headers={"User-Agent": USER_AGENT},
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = await client.get(url, params=query)
        except httpx.TimeoutException:
            raise _unavailable("timeout") from None
        except httpx.HTTPError:
            raise _unavailable("connection") from None
        if response.status_code != httpx.codes.OK:
            # 429 and 5xx are quota or vendor trouble; any other 4xx (a bad key, a rejected
            # request) is our configuration and needs attention.
            transient = response.status_code == httpx.codes.TOO_MANY_REQUESTS or (
                response.status_code >= 500
            )
            raise _unavailable(f"status_{response.status_code}", error=not transient) from None
        return _parse_features(response)


def _unavailable(category: str, *, error: bool = False) -> DependencyUnavailableError:
    logger.log(
        logging.ERROR if error else logging.WARNING,
        "geocoding_provider_failed provider=maptiler category=%s",
        category,
    )
    return DependencyUnavailableError(_DEPENDENCY)


def _parse_features(response: httpx.Response) -> list[Mapping[str, Any]]:
    try:
        body = response.json()
    except ValueError:
        raise _unavailable("invalid_response", error=True) from None
    features = body.get("features") if isinstance(body, dict) else None
    if not isinstance(features, list):
        raise _unavailable("invalid_response", error=True)
    return [feature for feature in features if isinstance(feature, dict)]


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _kind(place_type: object) -> GeocodingMatchKind:
    first = place_type[0] if isinstance(place_type, Sequence) and place_type else None
    return (
        _KINDS.get(first, GeocodingMatchKind.LOCALITY)
        if isinstance(first, str)
        else (GeocodingMatchKind.LOCALITY)
    )


def _to_match(feature: Mapping[str, Any]) -> GeocodingMatch | None:
    """A feature without a usable name or a `[lng, lat]` centre is dropped, not an error."""
    center = feature.get("center")
    if not (
        isinstance(center, list)
        and len(center) >= 2
        and all(
            isinstance(value, int | float) and not isinstance(value, bool) for value in center[:2]
        )
    ):
        return None
    lng, lat = float(center[0]), float(center[1])
    if not (-180.0 <= lng <= 180.0 and -90.0 <= lat <= 90.0):
        return None
    kind = _kind(feature.get("place_type"))
    place_name = _text(feature.get("place_name"))
    label = _text(feature.get("text")) or place_name
    number = _text(feature.get("address"))
    if kind is GeocodingMatchKind.ADDRESS and number and label:
        label = f"{label}, {number}"
    address_text = place_name or label
    if not label or not address_text:
        return None
    return GeocodingMatch(label=label, kind=kind, address_text=address_text, lat=lat, lng=lng)
