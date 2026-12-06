import base64
import hashlib
import hmac
from uuid import UUID, uuid4

import pytest

from app.modules.attendances.domain.rules.qr_token import (
    QrTokenClaims,
    QrTokenVerdict,
    check_qr_token,
    encode_qr_token,
    signed_payload,
    split_qr_token,
)
from app.modules.attendances.infrastructure.integrations.hmac_qr_token_signer import (
    HmacQrTokenSigner,
)

SIGNER_SEED = "synthetic-attendance-qr-secret-of-32-bytes"
EVENT_ID = UUID("6f1c1d2e-3b4a-4c5d-8e9f-a0b1c2d3e4f5")


def test_the_token_has_the_contract_layout() -> None:
    """`base64url(event_id ‖ version ‖ HMAC-SHA256(key, event_id ‖ version)[:16])`, no padding
    (attendances.md §2), computed here independently of the signer."""
    payload = EVENT_ID.bytes + (3).to_bytes(4, "big")
    tag = hmac.new(SIGNER_SEED.encode(), payload, hashlib.sha256).digest()[:16]
    expected = base64.urlsafe_b64encode(payload + tag).rstrip(b"=").decode()

    token = HmacQrTokenSigner(SIGNER_SEED).sign(EVENT_ID, 3)

    assert token == expected
    assert 16 <= len(token) <= 256
    assert "=" not in token


def test_the_token_is_deterministic_and_changes_with_the_version_and_the_key() -> None:
    signer = HmacQrTokenSigner(SIGNER_SEED)

    assert signer.sign(EVENT_ID, 1) == signer.sign(EVENT_ID, 1)
    assert signer.sign(EVENT_ID, 1) != signer.sign(EVENT_ID, 2)
    assert signer.sign(EVENT_ID, 1) != HmacQrTokenSigner(SIGNER_SEED + "x").sign(EVENT_ID, 1)


def test_the_signer_reads_back_its_own_token() -> None:
    signer = HmacQrTokenSigner(SIGNER_SEED)

    assert signer.read(signer.sign(EVENT_ID, 7)) == QrTokenClaims(event_id=EVENT_ID, key_version=7)


def test_a_token_of_another_key_or_a_changed_byte_is_not_read() -> None:
    token = HmacQrTokenSigner(SIGNER_SEED + "-other").sign(EVENT_ID, 1)
    raw = bytearray(base64.urlsafe_b64decode(token + "=="))
    raw[0] ^= 1
    tampered = base64.urlsafe_b64encode(bytes(raw)).rstrip(b"=").decode()
    signer = HmacQrTokenSigner(SIGNER_SEED)

    assert signer.read(token) is None
    assert signer.read(tampered) is None


@pytest.mark.parametrize(
    "token",
    ["", "short", "!" * 48, "ä" * 48, "A" * 47, "A" * 100, "AAAA" * 12 + "=="],
)
def test_a_malformed_token_is_not_read(token: str) -> None:
    assert HmacQrTokenSigner(SIGNER_SEED).read(token) is None


def test_a_token_has_exactly_one_spelling() -> None:
    signer = HmacQrTokenSigner(SIGNER_SEED)
    token = signer.sign(EVENT_ID, 1)
    swapped = token.translate(str.maketrans("-_", "+/"))
    variants = [
        token[:10] + "!" + token[10:],
        token + "\n",
        " " + token,
        token + "==",
        token[:-1] + chr(ord(token[-1]) ^ 1),
    ]
    if swapped != token:
        variants.append(swapped)

    for variant in variants:
        assert signer.read(variant) is None, variant
    assert signer.read(token) is not None


def test_version_zero_is_not_a_token() -> None:
    raw = EVENT_ID.bytes + bytes(4) + bytes(16)
    token = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    assert split_qr_token(token) is None
    with pytest.raises(ValueError):
        signed_payload(EVENT_ID, 0)


def test_encode_refuses_parts_of_the_wrong_length() -> None:
    with pytest.raises(ValueError):
        encode_qr_token(b"x" * 19, b"y" * 16)


def test_check_decides_valid_invalid_and_other_event() -> None:
    other = uuid4()

    assert check_qr_token(None, event_id=EVENT_ID, key_version=1) is QrTokenVerdict.INVALID
    assert (
        check_qr_token(QrTokenClaims(EVENT_ID, 1), event_id=EVENT_ID, key_version=1)
        is QrTokenVerdict.VALID
    )
    assert (
        check_qr_token(QrTokenClaims(EVENT_ID, 1), event_id=EVENT_ID, key_version=2)
        is QrTokenVerdict.INVALID
    )
    assert (
        check_qr_token(QrTokenClaims(other, 5), event_id=EVENT_ID, key_version=1)
        is QrTokenVerdict.OTHER_EVENT
    )
