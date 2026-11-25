"""Provider signing keys (JWKS) for Sign in with Apple and Google (BRQ-01 S4.1).

`JwksFetcher` is the port a verifier's keys come through: production fetches the provider's
JWKS over HTTPS, tests serve locally generated keys. `CachedJwks` keeps the keys for as long as
the provider's cache headers allow, refetches once for an unknown `kid` (key rotation) and
answers PROVIDER_UNAVAILABLE when the keys are unreachable and no valid cached key exists.
"""

import asyncio
import http.client
import json
import logging
import math
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.message import Message
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import jwt

from app.modules.auth.domain.exceptions import ProviderUnavailableError

logger = logging.getLogger(__name__)

APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"

SIGNING_ALGORITHM = "RS256"
# Without usable cache headers the keys are kept one hour; any lifetime is kept within bounds.
DEFAULT_CACHE_SECONDS = 3600.0
MIN_CACHE_SECONDS = 60.0
MAX_CACHE_SECONDS = 24 * 3600.0
# An unknown `kid` refetches at most once in this window, so tokens with made-up key ids cannot
# turn every request into a provider call.
UNKNOWN_KID_REFETCH_INTERVAL_SECONDS = 30.0
# After a failed fetch, requests answer PROVIDER_UNAVAILABLE without fetching for this long.
FAILED_FETCH_BACKOFF_SECONDS = 10.0
FETCH_TIMEOUT_SECONDS = 5.0
MAX_JWKS_BYTES = 256 * 1024

_MAX_AGE = re.compile(r"(?:^|,)\s*(?:s-)?max-age\s*=\s*\"?(\d+)\"?", re.IGNORECASE)
_NO_CACHE = re.compile(r"(?:^|,)\s*(?:no-store|no-cache)\s*(?:,|$)", re.IGNORECASE)


class JwksUnavailable(Exception):
    """The JWKS could not be fetched or read."""


@dataclass(frozen=True, slots=True)
class JwksResponse:
    """A fetched JWKS document and its cache lifetime from the response headers (None when the
    headers give none)."""

    document: Mapping[str, Any]
    max_age_seconds: float | None


class JwksFetcher(Protocol):
    async def fetch(self) -> JwksResponse:
        """Fetch the provider's JWKS; raise `JwksUnavailable` on any failure."""
        ...


def cache_lifetime(headers: Message | Mapping[str, str]) -> float | None:
    """Seconds the response may be cached: `Cache-Control: max-age` minus `Age`, else `Expires`
    minus `Date`; 0 for `no-store` / `no-cache`; None without usable headers."""
    cache_control = headers.get("Cache-Control") or ""
    if _NO_CACHE.search(cache_control):
        return 0.0
    match = _MAX_AGE.search(cache_control)
    if match is not None:
        age = headers.get("Age") or "0"
        try:
            age_seconds = float(age)
        except ValueError:
            age_seconds = 0.0
        if not math.isfinite(age_seconds) or age_seconds < 0:
            age_seconds = 0.0
        return max(float(match.group(1)) - age_seconds, 0.0)
    expires, date = headers.get("Expires"), headers.get("Date")
    if expires and date:
        try:
            return max(
                (parsedate_to_datetime(expires) - parsedate_to_datetime(date)).total_seconds(), 0.0
            )
        except TypeError, ValueError:
            return None
    return None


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


def signing_keys(document: Mapping[str, Any]) -> dict[str, jwt.PyJWK]:
    """The RS256 signature keys of a JWKS by `kid`; keys of another type, use or algorithm,
    and keys that cannot be read, are left out."""
    keys: dict[str, jwt.PyJWK] = {}
    entries = document.get("keys")
    if not isinstance(entries, list):
        return keys
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        kid = entry.get("kid")
        if not isinstance(kid, str) or not kid or entry.get("kty") != "RSA":
            continue
        if (
            entry.get("use", "sig") != "sig"
            or entry.get("alg", SIGNING_ALGORITHM) != SIGNING_ALGORITHM
        ):
            continue
        try:
            keys[kid] = jwt.PyJWK(entry, algorithm=SIGNING_ALGORITHM)
        except jwt.PyJWTError, ValueError, TypeError:
            continue
    return keys


class CachedJwks:
    """One provider's signing keys, shared by every request of the process.

    A key is valid while the cached document is within its lifetime (the provider's cache
    headers, kept within 60 s .. 24 h, one hour without headers). An expired cache is fetched
    again; an unknown `kid` refetches once (at most once per 30 s). When a fetch fails and no
    valid cached key has the `kid`, PROVIDER_UNAVAILABLE is raised (ERROR log); a valid cache is
    never dropped because a refetch failed.
    """

    def __init__(
        self,
        provider: str,
        fetcher: JwksFetcher,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._provider = provider
        self._fetcher = fetcher
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._expires_at = float("-inf")
        self._fetched_at = float("-inf")
        self._failed_at = float("-inf")
        self._lock: asyncio.Lock | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None

    @property
    def fetcher(self) -> JwksFetcher:
        return self._fetcher

    async def signing_key(self, kid: str) -> jwt.PyJWK | None:
        """The valid key with this `kid`, or None when the provider does not publish it.

        Single flight: one request fetches while concurrent ones wait for it and then answer
        from the refreshed cache."""
        key, decided = self._from_cache(kid, self._clock())
        if decided:
            return key
        async with self._fetch_lock():
            key, decided = self._from_cache(kid, self._clock())
            if decided:
                return key
            await self._refresh(self._clock())
        return self._keys.get(kid)

    def _from_cache(self, kid: str, now: float) -> tuple[jwt.PyJWK | None, bool]:
        """(key, True) when the cache answers without a fetch; (None, False) when a fetch is
        needed."""
        if now < self._expires_at:
            key = self._keys.get(kid)
            if key is not None:
                return key, True
            if now - self._fetched_at < UNKNOWN_KID_REFETCH_INTERVAL_SECONDS:
                return None, True
        return None, False

    def _fetch_lock(self) -> asyncio.Lock:
        """The single-flight lock of the running event loop (a lock is bound to one loop)."""
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    async def _refresh(self, now: float) -> None:
        if now - self._failed_at < FAILED_FETCH_BACKOFF_SECONDS:
            raise ProviderUnavailableError(provider=self._provider, reason="jwks_backoff")
        try:
            response = await self._fetcher.fetch()
            keys = signing_keys(response.document)
            if not keys:
                raise JwksUnavailable("no usable keys")
        except JwksUnavailable as error:
            self._failed_at = self._clock()
            logger.error("provider_jwks_unavailable provider=%s error=%s", self._provider, error)
            raise ProviderUnavailableError(
                provider=self._provider, reason="jwks_unreachable"
            ) from error
        lifetime = response.max_age_seconds
        if lifetime is None:
            lifetime = DEFAULT_CACHE_SECONDS
        lifetime = min(max(lifetime, MIN_CACHE_SECONDS), MAX_CACHE_SECONDS)
        fetched_at = self._clock()
        self._keys = keys
        self._fetched_at = fetched_at
        self._expires_at = fetched_at + lifetime
        logger.info(
            "provider_jwks_fetched provider=%s keys=%d cache_seconds=%d",
            self._provider,
            len(keys),
            int(lifetime),
        )
