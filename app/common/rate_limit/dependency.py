"""Guest rate limit of the guest-callable operations (BRQ-01 R3, A2, AC3; Q-E2-7).

Two independent counters, each at most 60 requests per rolling minute:
`ratelimit:guest:ip:{ip_hmac}` and `ratelimit:guest:instance:{instance_hmac}`. A request is
counted in every counter it has; the 61st within the minute in either counter is refused with
RATE_LIMITED and `details.retry_at`. The IP and the `X-Client-Instance` value are kept only as
HMACs in Redis keys that expire with the window, never anywhere else (BRQ-14 R10).

A route opts in with `dependencies=[Depends(guest_rate_limit(...))]` from `app/core/security.py`
(`fastapi-routes.mdc`). The dependency reads the request only, so it adds nothing to OpenAPI and
counts a request before its body or headers are validated.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from ipaddress import IPv6Address, ip_address, ip_network

from fastapi import Request

from app.common.rate_limit.exceptions import RateLimitedError
from app.common.rate_limit.hashing import IdentifierHasher
from app.common.rate_limit.store import RollingWindowCounter

GUEST_LIMIT = 60
GUEST_WINDOW = timedelta(minutes=1)
CLIENT_INSTANCE_HEADER = "X-Client-Instance"
_UNKNOWN_CLIENT = "unknown"
_IPV6_PREFIX = 64


def guest_ip_key(ip_hmac: str) -> str:
    return f"ratelimit:guest:ip:{ip_hmac}"


def guest_instance_key(instance_hmac: str) -> str:
    return f"ratelimit:guest:instance:{instance_hmac}"


def client_ip(request: Request) -> str:
    """The counter identity of the peer: an IPv4 address as is, an IPv6 address as its /64
    network (one subscriber usually holds a whole /64 and can rotate addresses inside it)."""
    host = request.client.host if request.client and request.client.host else None
    if host is None:
        return _UNKNOWN_CLIENT
    try:
        address = ip_address(host)
    except ValueError:
        return host
    if isinstance(address, IPv6Address) and address.ipv4_mapped is None:
        return str(ip_network(f"{address}/{_IPV6_PREFIX}", strict=False))
    return str(address.ipv4_mapped if isinstance(address, IPv6Address) else address)


def guest_rate_limit_keys(
    request: Request, hasher: IdentifierHasher, *, by_instance: bool
) -> list[str]:
    keys = [guest_ip_key(hasher.digest(client_ip(request)))]
    if by_instance:
        instance = (request.headers.get(CLIENT_INSTANCE_HEADER) or "").strip()
        if instance:
            keys.append(guest_instance_key(hasher.digest(instance)))
    return keys


class GuestRateLimit:
    """The route dependency; `by_instance=False` counts by IP only (an operation without
    `X-Client-Instance`, such as `auth_refresh_token`). A request without the header is counted
    by IP only."""

    def __init__(
        self,
        *,
        by_instance: bool,
        counter_for: Callable[[Request], RollingWindowCounter],
        hasher_for: Callable[[], IdentifierHasher],
        clock: Callable[[], datetime],
    ) -> None:
        self.by_instance = by_instance
        self._counter_for = counter_for
        self._hasher_for = hasher_for
        self._clock = clock

    async def __call__(self, request: Request) -> None:
        keys = guest_rate_limit_keys(request, self._hasher_for(), by_instance=self.by_instance)
        retry_at = await self._counter_for(request).hit(
            keys, limit=GUEST_LIMIT, window=GUEST_WINDOW, now=self._clock()
        )
        if retry_at is not None:
            raise RateLimitedError(retry_at=retry_at, counter="guest")


def guest_rate_limit_dependency(
    *,
    by_instance: bool,
    counter_for: Callable[[Request], RollingWindowCounter],
    hasher_for: Callable[[], IdentifierHasher],
    clock: Callable[[], datetime],
) -> GuestRateLimit:
    return GuestRateLimit(
        by_instance=by_instance, counter_for=counter_for, hasher_for=hasher_for, clock=clock
    )
