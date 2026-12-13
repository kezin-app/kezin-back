"""Per-user limit shared by both geo operations (geo-design.md §Rate limit; Q-E7-1), and the
limit of the staff address search, counted per staff account (D-37)."""

from datetime import timedelta

GEO_REQUEST_LIMIT = 30
GEO_WINDOW = timedelta(minutes=1)


def geo_rate_limit_key(user_id_hmac: str) -> str:
    """`ratelimit:geo:user:{hmac}`; the HMAC of the user id never leaves Redis."""
    return f"ratelimit:geo:user:{user_id_hmac}"


def geo_staff_rate_limit_key(staff_id_hmac: str) -> str:
    """`ratelimit:geo:staff:{hmac}`; the HMAC of the staff id never leaves Redis."""
    return f"ratelimit:geo:staff:{staff_id_hmac}"
