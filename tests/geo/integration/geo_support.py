"""Shared helpers of the geo API integration tests."""

from typing import Any

from fastapi.testclient import TestClient

from app.common.integrations.geocoding import BoundingBox, GeocodingMatch
from app.core.dependencies import get_geocoding_provider
from app.core.integrations.fakes.geocoding import FakeGeocodingProvider
from tests.integration_helpers import AuthenticatedUser, auth_headers, create_authenticated_user


class RecordingProvider:
    """The fake gazetteer with a record of every argument it received (the whole outbound
    request of the port: text or point, language and bbox, nothing else)."""

    def __init__(self, *, fail: bool = False) -> None:
        self._inner = FakeGeocodingProvider(fail=fail)
        self.searches: list[tuple[str, str, BoundingBox | None, int]] = []
        self.reverses: list[tuple[float, float, str]] = []

    async def search(
        self, text: str, language: str, bbox: BoundingBox | None, limit: int
    ) -> list[GeocodingMatch]:
        self.searches.append((text, language, bbox, limit))
        return await self._inner.search(text, language, bbox, limit)

    async def reverse(self, lat: float, lng: float, language: str) -> str | None:
        self.reverses.append((lat, lng, language))
        return await self._inner.reverse(lat, lng, language)


def install_provider(client: TestClient, *, fail: bool = False) -> RecordingProvider:
    provider = RecordingProvider(fail=fail)
    client.app.dependency_overrides[get_geocoding_provider] = lambda: provider  # type: ignore[attr-defined]
    return provider


def new_user(client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(client, integration_settings)


def headers_for(user: AuthenticatedUser, language: str = "en") -> dict[str, str]:
    return {**auth_headers(user.access_token), "Accept-Language": language}
