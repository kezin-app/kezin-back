"""The event QR token (attendances.md §2 `qr_key_version`; BRQ-06 R2, 4.7 qr_token, 4.9).

Layout: `base64url(event_id ‖ version ‖ tag)` without padding, where `event_id` is the 16 UUID
bytes, `version` is `qr_key_version` as 4 big-endian bytes and `tag` is
`HMAC-SHA256(server_key, event_id ‖ version)[:16]`. The token is derived on every read and never
stored; it carries no location. Computing and comparing the tag is the signer's job
(`QrTokenSigner`); this file holds the layout and the decision a scan makes from it.
"""

import base64
import binascii
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from uuid import UUID

EVENT_ID_BYTES: Final = 16
VERSION_BYTES: Final = 4
TAG_BYTES: Final = 16
_PAYLOAD_BYTES: Final = EVENT_ID_BYTES + VERSION_BYTES
_TOKEN_BYTES: Final = _PAYLOAD_BYTES + TAG_BYTES
_MAX_VERSION: Final = 2 ** (8 * VERSION_BYTES) - 1


@dataclass(frozen=True, slots=True)
class QrTokenClaims:
    """What a token with a valid tag says: the event and the key version it was made for."""

    event_id: UUID
    key_version: int


@dataclass(frozen=True, slots=True)
class QrTokenParts:
    """A token split into its signed payload and its tag; the tag is not checked yet."""

    claims: QrTokenClaims
    payload: bytes
    tag: bytes


class QrTokenVerdict(StrEnum):
    """What a scan of the path event decides from a token (attendances-design.md "Order of a
    scan", step 3)."""

    VALID = "valid"
    INVALID = "invalid"  # malformed, bad tag or a stale key version: QR_CODE_INVALID
    OTHER_EVENT = "other_event"  # a valid token of another event: QR_CODE_OTHER_EVENT


def signed_payload(event_id: UUID, key_version: int) -> bytes:
    """The bytes the tag covers: `event_id ‖ version`."""
    if not 1 <= key_version <= _MAX_VERSION:
        raise ValueError("qr_key_version out of range")
    return event_id.bytes + key_version.to_bytes(VERSION_BYTES, "big")


def encode_qr_token(payload: bytes, tag: bytes) -> str:
    if len(payload) != _PAYLOAD_BYTES or len(tag) != TAG_BYTES:
        raise ValueError("QR token parts have the wrong length")
    return base64.urlsafe_b64encode(payload + tag).rstrip(b"=").decode("ascii")


def split_qr_token(token: str) -> QrTokenParts | None:
    """The parts of a well-formed token, or None when it is not one: any character outside the
    base64url alphabet (`+`, `/`, whitespace, padding), a length other than 36 bytes, a
    non-canonical encoding, or version 0. One token has exactly one spelling."""
    try:
        raw = base64.b64decode(
            (token + "=" * (-len(token) % 4)).encode("ascii"), altchars=b"-_", validate=True
        )
    except binascii.Error, UnicodeEncodeError, ValueError:
        return None
    if (
        len(raw) != _TOKEN_BYTES
        or encode_qr_token(raw[:_PAYLOAD_BYTES], raw[_PAYLOAD_BYTES:]) != token
    ):
        return None
    payload, tag = raw[:_PAYLOAD_BYTES], raw[_PAYLOAD_BYTES:]
    key_version = int.from_bytes(payload[EVENT_ID_BYTES:], "big")
    if key_version < 1:
        return None
    claims = QrTokenClaims(event_id=UUID(bytes=payload[:EVENT_ID_BYTES]), key_version=key_version)
    return QrTokenParts(claims=claims, payload=payload, tag=tag)


def check_qr_token(
    claims: QrTokenClaims | None, *, event_id: UUID, key_version: int
) -> QrTokenVerdict:
    """`claims` is what the signer read from the token (None: malformed or bad tag). A token of
    another event is OTHER_EVENT whatever its version (BRQ-06 A6); a token of this event made
    for another key version is INVALID."""
    if claims is None:
        return QrTokenVerdict.INVALID
    if claims.event_id != event_id:
        return QrTokenVerdict.OTHER_EVENT
    if claims.key_version != key_version:
        return QrTokenVerdict.INVALID
    return QrTokenVerdict.VALID
