from fastapi import Request

from app.common.clock import utc_now
from app.common.rate_limit.dependency import GuestRateLimit, guest_rate_limit_dependency
from app.common.rate_limit.hashing import IdentifierHasher
from app.common.rate_limit.store import RedisRollingWindowCounter, RollingWindowCounter
from app.core.config import get_settings
from app.core.redis import get_redis


def get_identifier_hasher() -> IdentifierHasher:
    return IdentifierHasher(get_settings().auth_identifier_hmac_key)


def _rolling_window_counter(request: Request) -> RollingWindowCounter:
    return RedisRollingWindowCounter(get_redis(request))


def guest_rate_limit(*, by_instance: bool = True) -> GuestRateLimit:
    """The Redis guest limit (60 per rolling minute per IP and per `X-Client-Instance`).

    Declare it on a guest-callable route as `dependencies=[Depends(guest_rate_limit())]`;
    `by_instance=False` for an operation whose contract has no `X-Client-Instance` header.
    """
    return guest_rate_limit_dependency(
        by_instance=by_instance,
        counter_for=_rolling_window_counter,
        hasher_for=get_identifier_hasher,
        clock=utc_now,
    )
