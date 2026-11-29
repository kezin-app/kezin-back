"""Per-user limit shared by both geo operations (geo-design.md §Rate limit; Q-E7-1)."""

from datetime import timedelta

GEO_REQUEST_LIMIT = 30
GEO_WINDOW = timedelta(minutes=1)


def geo_rate_limit_key(user_id_hmac: str) -> str:
    """`ratelimit:geo:user:{hmac}`; the HMAC of the user id never leaves Redis."""
    return f"ratelimit:geo:user:{user_id_hmac}"
