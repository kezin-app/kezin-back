"""Provider signing keys (JWKS) for Sign in with Apple and Google (BRQ-01 S4.1): what the
fetcher and the cache share.

`JwksFetcher` is the port a verifier's keys come through: production fetches the provider's
JWKS over HTTPS (`HttpJwksFetcher`), tests serve locally generated keys. `CachedJwks` keeps the
keys for as long as the provider's cache headers allow, refetches once for an unknown `kid`
(key rotation) and answers PROVIDER_UNAVAILABLE when the keys are unreachable and no valid
cached key exists.
"""

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from email.message import Message
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import jwt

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
