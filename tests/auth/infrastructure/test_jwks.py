"""The cache lifetime and the signing keys of a JWKS response (story 2-6)."""

from email.message import Message

import pytest

from app.modules.auth.infrastructure.integrations._jwks import cache_lifetime, signing_keys
from tests.auth.provider_keys import public_jwk, rsa_key


def _headers(**values: str) -> Message:
    message = Message()
    for name, value in values.items():
        message[name.replace("_", "-")] = value
    return message


@pytest.mark.parametrize(
    ("headers", "lifetime"),
    [
        ({"Cache_Control": "public, max-age=19765, must-revalidate, no-transform"}, 19765.0),
        ({"Cache_Control": "public, max-age=600", "Age": "100"}, 500.0),
        ({"Cache_Control": "max-age=60", "Age": "100"}, 0.0),
        ({"Cache_Control": "no-store"}, 0.0),
        ({"Cache_Control": "private, no-cache"}, 0.0),
        (
            {
                "Date": "Wed, 25 Nov 2026 09:00:00 GMT",
                "Expires": "Wed, 25 Nov 2026 10:00:00 GMT",
            },
            3600.0,
        ),
        ({"Cache_Control": "max-age=600", "Age": "nan"}, 600.0),
        ({"Cache_Control": "max-age=600", "Age": "inf"}, 600.0),
        ({"Expires": "garbage", "Date": "Wed, 25 Nov 2026 09:00:00 GMT"}, None),
        ({}, None),
    ],
)
def test_cache_lifetime_follows_the_response_headers(
    headers: dict[str, str], lifetime: float | None
) -> None:
    assert cache_lifetime(_headers(**headers)) == lifetime


def test_only_rs256_signature_keys_are_read_from_a_jwks() -> None:
    good = public_jwk("good", rsa_key("good"))
    document = {
        "keys": [
            good,
            {**public_jwk("enc", rsa_key("good")), "use": "enc"},
            {**public_jwk("ps", rsa_key("good")), "alg": "PS256"},
            {"kid": "ec", "kty": "EC", "crv": "P-256", "x": "x", "y": "y"},
            {"kid": "broken", "kty": "RSA", "n": "!", "e": "AQAB"},
            "not-a-key",
        ]
    }

    assert set(signing_keys(document)) == {"good"}
    assert signing_keys({"keys": "nope"}) == {}
