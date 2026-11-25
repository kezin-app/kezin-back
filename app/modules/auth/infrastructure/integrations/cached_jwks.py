import asyncio
import logging
import time
from collections.abc import Callable

import jwt

from app.modules.auth.domain.exceptions import ProviderUnavailableError
from app.modules.auth.infrastructure.integrations._jwks import (
    DEFAULT_CACHE_SECONDS,
    FAILED_FETCH_BACKOFF_SECONDS,
    MAX_CACHE_SECONDS,
    MIN_CACHE_SECONDS,
    UNKNOWN_KID_REFETCH_INTERVAL_SECONDS,
    JwksFetcher,
    JwksUnavailable,
    signing_keys,
)

logger = logging.getLogger(__name__)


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
