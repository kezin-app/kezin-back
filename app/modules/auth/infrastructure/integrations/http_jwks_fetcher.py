import asyncio
import http.client
import json
import urllib.error
import urllib.request

from app.modules.auth.infrastructure.integrations._jwks import (
    FETCH_TIMEOUT_SECONDS,
    MAX_JWKS_BYTES,
    JwksResponse,
    JwksUnavailable,
    cache_lifetime,
)

APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"


class HttpJwksFetcher:
    """Fetches a JWKS over HTTPS with the standard library, in a worker thread."""

    def __init__(self, url: str, *, timeout_seconds: float = FETCH_TIMEOUT_SECONDS) -> None:
        if not url.startswith("https://"):
            raise ValueError("a JWKS URL must use https")
        self._url = url
        self._timeout = timeout_seconds

    @property
    def url(self) -> str:
        return self._url

    async def fetch(self) -> JwksResponse:
        return await asyncio.to_thread(self._fetch)

    def _fetch(self) -> JwksResponse:
        request = urllib.request.Request(self._url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                if response.status != 200:
                    raise JwksUnavailable(f"status {response.status}")
                # urllib follows redirects; a redirect off https is not trusted.
                if not response.geturl().startswith("https://"):
                    raise JwksUnavailable("redirected off https")
                body = response.read(MAX_JWKS_BYTES + 1)
                headers = response.headers
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            OSError,
            ValueError,
            RecursionError,
        ) as error:
            raise JwksUnavailable(type(error).__name__) from error
        if len(body) > MAX_JWKS_BYTES:
            raise JwksUnavailable("too large")
        try:
            document = json.loads(body)
        except ValueError as error:
            raise JwksUnavailable("not json") from error
        if not isinstance(document, dict):
            raise JwksUnavailable("not an object")
        return JwksResponse(document=document, max_age_seconds=cache_lifetime(headers))
