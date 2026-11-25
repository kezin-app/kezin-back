import logging
from datetime import UTC, datetime

import pytest

from app.common.authorization.restriction import SessionRestriction, SessionScope
from app.modules.auth.application.token_claims import SessionClaims, parse_session_claims
from app.modules.auth.domain.exceptions import InvalidTokenError

CLAIMS_LOGGER = "app.modules.auth.application.token_claims"
BLOCKED_UNTIL = datetime(2026, 12, 31, 18, 0, tzinfo=UTC)
TEMPLATE_PAYLOAD: dict[str, object] = {
    "sub": "00000000-0000-0000-0000-000000000001",
    "sid": "00000000-0000-0000-0000-000000000002",
    "role": "user",
    "av": 1,
    "typ": "access",
}


def _payload(**claims: object) -> dict[str, object]:
    return {**TEMPLATE_PAYLOAD, **claims}


def parse_session_restriction(payload: dict[str, object]) -> SessionRestriction | None:
    claims = parse_session_claims(payload)
    assert (claims.scope is SessionScope.ACCOUNT_RESTRICTED) == (claims.restriction is not None)
    return claims.restriction


def test_template_token_without_scope_is_unrestricted() -> None:
    assert parse_session_claims(TEMPLATE_PAYLOAD) == SessionClaims(scope=None, restriction=None)


def test_full_scope_is_unrestricted() -> None:
    assert parse_session_claims(_payload(scope="full")) == SessionClaims(
        scope=SessionScope.FULL,
        restriction=None,
    )


@pytest.mark.parametrize("restriction", ["suspended", "banned", "unknown-kind"])
def test_restricted_scope_keeps_the_raw_restriction_claim(restriction: str) -> None:
    parsed = parse_session_restriction(
        _payload(scope="account_restricted", restriction=restriction)
    )

    assert parsed == SessionRestriction(restriction=restriction, blocked_until=None)
    assert (
        parse_session_claims(_payload(scope="account_restricted", restriction=restriction)).scope
        is SessionScope.ACCOUNT_RESTRICTED
    )


@pytest.mark.parametrize("payload_restriction", [{}, {"restriction": None}])
def test_restricted_scope_without_a_restriction_claim_is_kept_as_missing(
    payload_restriction: dict[str, object],
) -> None:
    parsed = parse_session_restriction(_payload(scope="account_restricted", **payload_restriction))

    assert parsed == SessionRestriction(restriction=None)


@pytest.mark.parametrize("value", [1, True, ["suspended"], {"kind": "suspended"}])
def test_restriction_claim_of_another_type_is_an_unknown_restriction(value: object) -> None:
    parsed = parse_session_restriction(_payload(scope="account_restricted", restriction=value))

    assert parsed is not None
    assert parsed.restriction is not None
    assert parsed.kind is None


@pytest.mark.parametrize("value", [int(BLOCKED_UNTIL.timestamp()), BLOCKED_UNTIL.timestamp()])
def test_blocked_until_is_read_as_a_numeric_date(value: int | float) -> None:
    parsed = parse_session_restriction(
        _payload(scope="account_restricted", restriction="suspended", blocked_until=value)
    )

    assert parsed is not None
    assert parsed.blocked_until == BLOCKED_UNTIL


@pytest.mark.parametrize("value", ["2026-12-31T18:00:00Z", None, True, 10**20, float("nan")])
def test_malformed_blocked_until_is_an_invalid_token(
    value: object,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger=CLAIMS_LOGGER)

    with pytest.raises(InvalidTokenError):
        parse_session_restriction(
            _payload(scope="account_restricted", restriction="banned", blocked_until=value)
        )
    assert "claim=blocked_until" in caplog.text


@pytest.mark.parametrize(
    "scope", ["FULL", "ACCOUNT_RESTRICTED", "", "admin", None, 1, ["account_restricted"]]
)
def test_unknown_scope_is_an_invalid_token_with_a_warning(
    scope: object,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger=CLAIMS_LOGGER)

    with pytest.raises(InvalidTokenError):
        parse_session_restriction(_payload(scope=scope, restriction="suspended"))
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "claim=scope reason=unknown_scope" in caplog.text


@pytest.mark.parametrize(
    "claims",
    [{"restriction": "suspended"}, {"blocked_until": int(BLOCKED_UNTIL.timestamp())}],
)
@pytest.mark.parametrize("scope", [None, "full"])
def test_restriction_claims_without_the_restricted_scope_are_an_invalid_token(
    claims: dict[str, object],
    scope: str | None,
) -> None:
    payload = _payload(**claims) if scope is None else _payload(scope=scope, **claims)

    with pytest.raises(InvalidTokenError):
        parse_session_claims(payload)
