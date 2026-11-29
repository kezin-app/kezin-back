import asyncio
import logging

import httpx
import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import GeocodingMatchKind
from app.modules.geo.infrastructure.integrations.maptiler_geocoding_provider import (
    USER_AGENT,
    MapTilerGeocodingProvider,
)

KEY = "synthetic-maptiler-key"
BASE = "https://maptiler.example.test"

_SEARCH_BODY = {
    "type": "FeatureCollection",
    "features": [
        {
            "place_type": ["address"],
            "text": "Abay Avenue",
            "address": "44",
            "place_name": "Abay Avenue 44, Almaty",
            "center": [76.9286, 43.2402],
        },
        {
            "place_type": ["street"],
            "text": "Zhibek Zholy Street",
            "place_name": "Zhibek Zholy Street, Almaty",
            "center": [76.9437, 43.2617],
        },
        {
            "place_type": ["poi"],
            "text": "Panfilov Park",
            "place_name": "Panfilov Park, Almaty",
            "center": [76.9532, 43.2587],
        },
        {
            "place_type": ["municipality"],
            "text": "Almaty",
            "place_name": "Almaty, Kazakhstan",
            "center": [76.945, 43.238],
        },
        {"place_type": ["poi"], "text": "No centre", "place_name": "No centre"},
        {"place_type": ["poi"], "text": "", "place_name": "", "center": [1, 2]},
    ],
}


def _provider(handler: httpx.MockTransport) -> MapTilerGeocodingProvider:
    return MapTilerGeocodingProvider(api_key=KEY, base_url=BASE + "/", transport=handler)


def _recording(
    requests: list[httpx.Request], response: httpx.Response | Exception
) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if isinstance(response, Exception):
            raise response
        return response

    return httpx.MockTransport(handle)


def test_search_maps_features_and_sends_only_text_language_bbox_limit_and_key() -> None:
    requests: list[httpx.Request] = []
    provider = _provider(_recording(requests, httpx.Response(200, json=_SEARCH_BODY)))

    matches = asyncio.run(
        provider.search("абая 44/2?", "ru", (76.74, 43.03, 77.16, 43.4), limit=10)
    )

    assert [(m.label, m.kind) for m in matches] == [
        ("Abay Avenue, 44", GeocodingMatchKind.ADDRESS),
        ("Zhibek Zholy Street", GeocodingMatchKind.STREET),
        ("Panfilov Park", GeocodingMatchKind.POI),
        ("Almaty", GeocodingMatchKind.LOCALITY),
    ]
    assert matches[0].address_text == "Abay Avenue 44, Almaty"
    assert (matches[0].lat, matches[0].lng) == (43.2402, 76.9286)
    (request,) = requests
    assert request.method == "GET"
    assert request.url.raw_path.startswith(b"/geocoding/%D0%B0%D0%B1%D0%B0%D1%8F%2044%2F2%3F.json?")
    assert dict(request.url.params) == {
        "language": "ru",
        "limit": "10",
        "bbox": "76.74,43.03,77.16,43.4",
        "key": KEY,
    }


def test_search_honours_the_limit_and_omits_an_absent_bbox() -> None:
    requests: list[httpx.Request] = []
    provider = _provider(_recording(requests, httpx.Response(200, json=_SEARCH_BODY)))

    matches = asyncio.run(provider.search("abay", "en", None, limit=2))

    assert len(matches) == 2
    assert "bbox" not in requests[0].url.params
    assert requests[0].url.params["limit"] == "2"


def test_no_match_is_an_empty_list() -> None:
    provider = _provider(_recording([], httpx.Response(200, json={"features": []})))

    assert asyncio.run(provider.search("zzz", "en", None, limit=5)) == []


def test_reverse_returns_the_first_usable_place_name_or_none() -> None:
    requests: list[httpx.Request] = []
    provider = _provider(_recording(requests, httpx.Response(200, json=_SEARCH_BODY)))

    address = asyncio.run(provider.reverse(43.2402, 76.9286, "kk"))

    assert address == "Abay Avenue 44, Almaty"
    assert requests[0].url.path == "/geocoding/76.9286,43.2402.json"
    assert dict(requests[0].url.params) == {"language": "kk", "limit": "1", "key": KEY}
    empty = _provider(_recording([], httpx.Response(200, json={"features": []})))
    assert asyncio.run(empty.reverse(50.0, 60.0, "en")) is None


def test_the_outbound_request_has_a_generic_agent_and_no_forwarding_headers() -> None:
    requests: list[httpx.Request] = []
    provider = _provider(_recording(requests, httpx.Response(200, json={"features": []})))

    asyncio.run(provider.search("abay", "en", None, limit=5))

    headers = {name.lower(): value for name, value in requests[0].headers.items()}
    assert headers["user-agent"] == USER_AGENT == "kezin-geo/1"
    for forbidden in (
        "x-forwarded-for",
        "x-real-ip",
        "x-request-id",
        "cookie",
        "authorization",
        "forwarded",
        "referer",
    ):
        assert forbidden not in headers
    assert set(headers) <= {"host", "accept", "accept-encoding", "connection", "user-agent"}


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(429, json={"message": "quota"}),
        httpx.Response(500),
        httpx.Response(503),
        httpx.Response(403, json={"message": "invalid key"}),
        httpx.Response(400),
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, json={"features": "nope"}),
        httpx.ReadTimeout("slow " + KEY),
        httpx.ConnectTimeout("slow"),
        httpx.ConnectError("down " + BASE + "?key=" + KEY),
    ],
)
def test_every_failure_is_a_dependency_unavailable_for_both_operations(
    failure: httpx.Response | Exception,
) -> None:
    provider = _provider(_recording([], failure))

    with pytest.raises(DependencyUnavailableError) as search_error:
        asyncio.run(provider.search("abay", "en", None, limit=5))
    with pytest.raises(DependencyUnavailableError):
        asyncio.run(provider.reverse(43.2, 76.9, "en"))

    assert search_error.value.dependency == "geocoding"


def test_logs_hold_a_failure_category_and_never_the_key_text_or_point(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    for failure in (
        httpx.ConnectError("down " + BASE + "?key=" + KEY),
        httpx.Response(403, text=KEY),
    ):
        provider = _provider(_recording([], failure))
        with pytest.raises(DependencyUnavailableError):
            asyncio.run(provider.search("secret-search-text", "en", None, limit=5))
        with pytest.raises(DependencyUnavailableError):
            asyncio.run(provider.reverse(43.123456, 76.654321, "en"))

    assert not any(record.name.startswith("httpx") for record in caplog.records)
    logged = "\n".join(record.getMessage() + str(record.exc_info) for record in caplog.records)
    assert "category=connection" in logged
    assert "category=status_403" in logged
    for secret in (KEY, "secret-search-text", "43.123456", "76.654321", "maptiler.example.test"):
        assert secret not in logged
    levels = {
        r.getMessage().split("category=")[1]: r.levelno
        for r in caplog.records
        if "category=" in r.getMessage()
    }
    assert levels["connection"] == logging.WARNING
    assert levels["status_403"] == logging.ERROR


def test_the_failure_does_not_chain_the_transport_error() -> None:
    provider = _provider(_recording([], httpx.ConnectError("down ?key=" + KEY)))

    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(provider.search("abay", "en", None, limit=5))

    assert error.value.__cause__ is None
    assert error.value.__suppress_context__
