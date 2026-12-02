import base64
import binascii
import hashlib
import hmac
from uuid import UUID

_TAG_BYTES = 16
_ID_BYTES = 16


class HmacLinkTokenCodec:
    """`base64url(id || HMAC-SHA256(server_key, id)[:16])`, without padding, checked in constant
    time (invitations.md §2; AD-1, AD-15)."""

    def __init__(self, key: str) -> None:
        self._key = key.encode("utf-8")

    def _tag(self, id_bytes: bytes) -> bytes:
        return hmac.new(self._key, id_bytes, hashlib.sha256).digest()[:_TAG_BYTES]

    def encode(self, link_id: UUID) -> str:
        id_bytes = link_id.bytes
        raw = id_bytes + self._tag(id_bytes)
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    def decode(self, token: str) -> UUID | None:
        try:
            padded = token + "=" * (-len(token) % 4)
            raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        except binascii.Error, UnicodeEncodeError, ValueError:
            return None
        if len(raw) != _ID_BYTES + _TAG_BYTES:
            return None
        id_bytes, tag = raw[:_ID_BYTES], raw[_ID_BYTES:]
        if not hmac.compare_digest(tag, self._tag(id_bytes)):
            return None
        return UUID(bytes=id_bytes)
