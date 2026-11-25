"""Keyed hashes of client identifiers used in Redis keys (BRQ-01 R3, R8; BRQ-14 R10).

A phone number, an IP address or an `X-Client-Instance` value never appears in a Redis key or a
log line in clear: keys carry its HMAC-SHA-256 under a server key (`AUTH_IDENTIFIER_HMAC_KEY`).
"""

import hashlib
import hmac


def hmac_sha256_hex(key: bytes, value: str) -> str:
    """HMAC-SHA-256 of `value` under `key`, as lowercase hex; the one keyed hash of the app."""
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()


class IdentifierHasher:
    """HMAC-SHA-256 of an identifier under one server key, as lowercase hex."""

    def __init__(self, key: str) -> None:
        if not key:
            raise ValueError("the identifier HMAC key must not be empty")
        self._key = key.encode("utf-8")

    def digest(self, value: str) -> str:
        return hmac_sha256_hex(self._key, value)
