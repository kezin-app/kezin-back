import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.authorization.restriction import SessionScope
from app.modules.auth.application.mappers.access_claims_mapper import (
    ACCESS_TOKEN_CLAIMS,
    AccessClaims,
    parse_access_token_claims,
)
from app.modules.auth.domain.enums import SessionKind
from app.modules.auth.domain.exceptions import InvalidTokenError

CLAIMS_LOGGER = "app.modules.auth.application.mappers.access_claims_mapper"
EXPIRES_AT = datetime(2026, 11, 25, 12, 15, tzinfo=UTC)


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "sub": str(uuid4()),
        "sid": str(uuid4()),
        "kind": "app",
        "role": "user",
        "scope": "full",
        "ver": 3,
        "iat": int(EXPIRES_AT.timestamp()) - 900,
        "exp": int(EXPIRES_AT.timestamp()),
    }
    payload.update(overrides)
    return payload


def _rejected(
    caplog: pytest.LogCaptureFixture, payload: dict[str, object], claim: str, reason: str
) -> None:
    caplog.set_level(logging.WARNING, logger=CLAIMS_LOGGER)
    with pytest.raises(InvalidTokenError):
        parse_access_token_claims(payload)
    warnings = [record.getMessage() for record in caplog.records if record.name == CLAIMS_LOGGER]
    assert warnings == [f"access_token_claim_invalid claim={claim} reason={reason}"]


def test_the_claim_set_is_exactly_the_contract_set() -> None:
    assert ACCESS_TOKEN_CLAIMS == {"sub", "sid", "kind", "role", "scope", "ver", "iat", "exp"}


@pytest.mark.parametrize("scope", list(SessionScope))
def test_contract_claims_are_parsed(scope: SessionScope) -> None:
    payload = _payload(scope=scope.value)

    claims = parse_access_token_claims(payload)

    assert claims == AccessClaims(
        user_id=claims.user_id,
        session_id=claims.session_id,
        kind=SessionKind.APP,
        role="user",
        scope=scope,
        authorization_version=3,
        expires_at=EXPIRES_AT,
    )
    assert str(claims.user_id) == payload["sub"]
    assert str(claims.session_id) == payload["sid"]


@pytest.mark.parametrize(
    "claims",
    [
        {"restriction": "suspended"},
        {"blocked_until": 1_800_000_000},
        {"restriction": "banned", "blocked_until": 1_800_000_000},
    ],
)
def test_the_provisional_restriction_claims_make_the_token_invalid(
    caplog: pytest.LogCaptureFixture, claims: dict[str, object]
) -> None:
    payload = _payload(scope="account_restricted", **claims)

    _rejected(caplog, payload, ",".join(sorted(claims)), "unknown_claim")


@pytest.mark.parametrize("claim", ["typ", "av", "jti", "iss"])
def test_any_other_claim_makes_the_token_invalid(
    caplog: pytest.LogCaptureFixture, claim: str
) -> None:
    _rejected(caplog, _payload(**{claim: "x"}), claim, "unknown_claim")


@pytest.mark.parametrize("claim", sorted(ACCESS_TOKEN_CLAIMS))
def test_a_missing_claim_makes_the_token_invalid(
    caplog: pytest.LogCaptureFixture, claim: str
) -> None:
    payload = _payload()
    del payload[claim]

    _rejected(caplog, payload, claim, "missing_claim")


@pytest.mark.parametrize(
    ("claim", "value", "reason"),
    [
        ("sub", "not-a-uuid", "not_a_uuid"),
        ("sub", 7, "not_a_string"),
        ("sid", None, "not_a_string"),
        ("kind", "robot", "unknown_value"),
        ("role", "owner", "unknown_value"),
        ("role", "USER", "unknown_value"),
        ("scope", "FULL", "unknown_value"),
        ("scope", "", "unknown_value"),
        ("scope", None, "unknown_value"),
        ("ver", "3", "not_an_integer"),
        ("ver", True, "not_an_integer"),
        ("ver", 1.5, "not_an_integer"),
        ("ver", 0, "not_positive"),
        ("iat", "now", "not_an_integer"),
        ("exp", 10**20, "out_of_range"),
    ],
)
def test_a_value_outside_the_contract_makes_the_token_invalid(
    caplog: pytest.LogCaptureFixture, claim: str, value: object, reason: str
) -> None:
    _rejected(caplog, _payload(**{claim: value}), claim, reason)


def test_claim_values_are_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    payload = _payload(scope="secret-scope-value")

    with pytest.raises(InvalidTokenError):
        parse_access_token_claims(payload)

    assert "secret-scope-value" not in caplog.text
    assert str(payload["sub"]) not in caplog.text
