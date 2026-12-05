from datetime import timedelta

import pytest

from app.modules.chats.domain.rules.socket_session import (
    CLOSE_FORBIDDEN,
    CLOSE_UNAUTHORIZED,
    close_code_for_token_error,
    closes_on_status_change,
    refusal_of_claims,
    socket_live_until,
)
from tests.chats.fakes import NOW


@pytest.mark.parametrize(
    "code",
    [
        "INVALID_TOKEN",
        "TOKEN_EXPIRED",
        "SESSION_REVOKED",
        "SESSION_EXPIRED",
        "SESSION_IDLE_EXPIRED",
    ],
)
def test_a_refused_token_closes_with_4401(code: str) -> None:
    assert close_code_for_token_error(code) == CLOSE_UNAUTHORIZED


@pytest.mark.parametrize(
    "code", ["FORBIDDEN", "ACCOUNT_SUSPENDED", "ACCOUNT_BANNED", "ACCOUNT_DELETION_PENDING"]
)
def test_a_forbidden_account_closes_with_4403(code: str) -> None:
    assert close_code_for_token_error(code) == CLOSE_FORBIDDEN


def test_a_dependency_failure_is_not_a_close_code() -> None:
    assert close_code_for_token_error("DEPENDENCY_UNAVAILABLE") is None


def test_an_active_app_session_may_hold_a_socket() -> None:
    assert refusal_of_claims(kind="app", scope="full", status="active") is None


@pytest.mark.parametrize(
    ("kind", "scope", "status"),
    [
        ("staff", "full", "active"),
        ("app", "account_restricted", "active"),
        ("app", "full", "suspended"),
        ("app", "full", "banned"),
    ],
)
def test_a_staff_restricted_or_inactive_session_is_refused_with_4403(
    kind: str, scope: str, status: str
) -> None:
    assert refusal_of_claims(kind=kind, scope=scope, status=status) == CLOSE_FORBIDDEN


def test_a_socket_lives_for_the_idle_window() -> None:
    assert socket_live_until(NOW, timedelta(seconds=90)) == NOW + timedelta(seconds=90)


@pytest.mark.parametrize(
    ("previous", "status", "closes"),
    [
        ("active", "suspended", True),
        ("active", "banned", True),
        ("active", "deletion_requested", True),
        ("active", "deleted", True),
        ("suspended", "banned", False),
        ("suspended", "active", False),
        ("active", "active", False),
    ],
)
def test_only_leaving_active_closes_the_sockets(previous: str, status: str, closes: bool) -> None:
    assert closes_on_status_change(previous, status) is closes
