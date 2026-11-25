from datetime import UTC, datetime

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.common.rate_limit.dependency import GuestRateLimit, guest_rate_limit_dependency
from app.common.rate_limit.hashing import IdentifierHasher
from app.common.rate_limit.store import RedisRollingWindowCounter, RollingWindowCounter
from app.core.config import get_settings
from app.core.redis import get_redis

# Template in-memory IP limiter; only the template e-mail sign-in routes use it, and it goes
# with them (story 2-9). Contract guest operations use `guest_rate_limit` below.
limiter = Limiter(key_func=get_remote_address)


def get_identifier_hasher() -> IdentifierHasher:
    return IdentifierHasher(get_settings().auth_identifier_hmac_key)


def _rolling_window_counter(request: Request) -> RollingWindowCounter:
    return RedisRollingWindowCounter(get_redis(request))


def _utc_now() -> datetime:
    return datetime.now(UTC)


def guest_rate_limit(*, by_instance: bool = True) -> GuestRateLimit:
    """The Redis guest limit (60 per rolling minute per IP and per `X-Client-Instance`).

    Declare it on a guest-callable route as `dependencies=[Depends(guest_rate_limit())]`;
    `by_instance=False` for an operation whose contract has no `X-Client-Instance` header.
    """
    return guest_rate_limit_dependency(
        by_instance=by_instance,
        counter_for=_rolling_window_counter,
        hasher_for=get_identifier_hasher,
        clock=_utc_now,
    )
