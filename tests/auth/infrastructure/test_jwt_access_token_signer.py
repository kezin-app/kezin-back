from datetime import UTC, datetime
from uuid import uuid4

import jwt
import pytest

from app.modules.auth.domain.exceptions import InvalidTokenError, TokenExpiredError
from app.modules.auth.domain.interfaces.integrations import AccessTokenPayload
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)

SECRET = "synthetic-test-secret-at-least-32-bytes"


def _signer(minutes: int = 15) -> JwtAccessTokenSigner:
    return JwtAccessTokenSigner(secret=SECRET, algorithm="HS256", access_expire_minutes=minutes)


def test_jwt_access_token_signer_signs_exactly_the_contract_claims() -> None:
    user_id = uuid4()
    session_id = uuid4()
    signer = _signer()

    signed = signer.create_access_token(
        AccessTokenPayload(
            user_id=user_id,
            session_id=session_id,
            kind="app",
            role="admin",
            scope="account_restricted",
            authorization_version=3,
        )
    )
    payload = signer.decode_access_token(signed.token)

    assert payload == {
        "sub": str(user_id),
        "sid": str(session_id),
        "kind": "app",
        "role": "admin",
        "scope": "account_restricted",
        "ver": 3,
        "iat": payload["iat"],
        "exp": int(signed.expires_at.timestamp()),
    }
    assert payload["exp"] - payload["iat"] == 15 * 60  # type: ignore[operator]
    assert signed.expires_at > datetime.now(UTC)


@pytest.mark.parametrize(
    "token",
    [
        "not-a-token",
        jwt.encode(
            {"sub": "x", "exp": 4_000_000_000, "iat": 1}, "other-synthetic-secret-of-32-bytes-long"
        ),
        jwt.encode({"sub": "x", "exp": 4_000_000_000}, SECRET),
        jwt.encode({"sub": "x", "iat": 1}, SECRET),
    ],
)
def test_jwt_access_token_signer_rejects_invalid_tokens(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        _signer().decode_access_token(token)


def test_jwt_access_token_signer_reports_an_expired_token() -> None:
    token = jwt.encode({"sub": "x", "iat": 1, "exp": 2}, SECRET)

    with pytest.raises(TokenExpiredError):
        _signer().decode_access_token(token)


def test_jwt_access_token_signer_refuses_a_lifetime_under_a_minute() -> None:
    with pytest.raises(ValueError, match="at least one minute"):
        _signer(0)
