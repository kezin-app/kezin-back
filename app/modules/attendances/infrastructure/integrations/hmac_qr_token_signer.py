import hashlib
import hmac
from uuid import UUID

from app.modules.attendances.domain.rules.qr_token import (
    TAG_BYTES,
    QrTokenClaims,
    encode_qr_token,
    signed_payload,
    split_qr_token,
)


class HmacQrTokenSigner:
    """`QrTokenSigner` with HMAC-SHA256 over `event_id ‖ version`, the tag cut to 16 bytes and
    compared in constant time (attendances.md §2; D-ATT-4). The key comes from settings."""

    def __init__(self, key: str) -> None:
        self._key = key.encode("utf-8")

    def _tag(self, payload: bytes) -> bytes:
        return hmac.new(self._key, payload, hashlib.sha256).digest()[:TAG_BYTES]

    def sign(self, event_id: UUID, key_version: int) -> str:
        payload = signed_payload(event_id, key_version)
        return encode_qr_token(payload, self._tag(payload))

    def read(self, token: str) -> QrTokenClaims | None:
        parts = split_qr_token(token)
        if parts is None or not hmac.compare_digest(parts.tag, self._tag(parts.payload)):
            return None
        return parts.claims
