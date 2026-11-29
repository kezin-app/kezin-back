"""The staff, audit and phone-challenge ports match `_ports.md` (admin foundation, story 13-1)."""

import inspect
from typing import Any

import pytest

from app.common.contracts import audit, phone_challenge, staff_alerts, staff_credentials

_SESSION = "session"


def _parameters(port: type, method: str) -> list[str]:
    return list(inspect.signature(getattr(port, method)).parameters)[1:]


@pytest.mark.parametrize(
    ("port", "method", "parameters"),
    [
        (
            staff_credentials.StaffCredentialService,
            "create_credentials",
            [_SESSION, "user_id", "email", "is_emergency"],
        ),
        (staff_credentials.StaffCredentialService, "reissue_setup_link", [_SESSION, "user_id"]),
        (staff_credentials.StaffCredentialService, "revoke_staff_sessions", [_SESSION, "user_id"]),
        (staff_credentials.StaffCredentialService, "disable", [_SESSION, "user_id"]),
        (staff_credentials.StaffCredentialService, "enable", [_SESSION, "user_id"]),
        (staff_credentials.StaffCredentialReader, "get_staff_accounts", ["user_ids"]),
        (phone_challenge.PhoneChallengeService, "send_code", [_SESSION, "user_id"]),
        (phone_challenge.PhoneChallengeService, "verify", [_SESSION, "challenge_id", "code"]),
        (audit.AuditService, "record_action", [_SESSION, "entry"]),
        (audit.AuditService, "record_access", [_SESSION, "entry"]),
        (
            staff_alerts.StaffAlertService,
            "send",
            [_SESSION, "alert_type", "roles", "object_type", "object_id", "params"],
        ),
    ],
)
def test_port_method_has_the_registry_signature(
    port: type, method: str, parameters: list[str]
) -> None:
    assert inspect.iscoroutinefunction(getattr(port, method))
    assert _parameters(port, method) == parameters


def test_each_port_declares_only_the_registry_methods() -> None:
    def methods(port: type) -> set[str]:
        return {name for name, member in vars(port).items() if inspect.iscoroutinefunction(member)}

    assert methods(staff_credentials.StaffCredentialService) == {
        "create_credentials",
        "reissue_setup_link",
        "revoke_staff_sessions",
        "disable",
        "enable",
    }
    assert methods(staff_credentials.StaffCredentialReader) == {"get_staff_accounts"}
    assert methods(phone_challenge.PhoneChallengeService) == {"send_code", "verify"}
    assert methods(audit.AuditService) == {"record_action", "record_access"}
    assert methods(staff_alerts.StaffAlertService) == {"send"}


def test_value_types_have_the_registry_fields() -> None:
    def fields(value_type: Any) -> list[str]:
        return list(value_type.__dataclass_fields__)

    assert fields(staff_credentials.StaffSetupInvite) == ["setup_token", "expires_at"]
    assert fields(staff_credentials.StaffAccountState) == [
        "email",
        "account_state",
        "is_emergency",
        "last_sign_in_at",
    ]
    assert fields(phone_challenge.PhoneChallenge) == ["challenge_id", "expires_at"]
    assert fields(audit.AuditActor) == [
        "actor_kind",
        "actor_id",
        "actor_role",
        "session_id",
        "is_emergency",
    ]
    assert fields(audit.AuditActionInput) == [
        "actor",
        "action",
        "module",
        "object_type",
        "object_id",
        "case_id",
        "rule_code",
        "reason",
        "evidence_ref",
        "authority_order_ref",
        "details",
    ]
    assert fields(audit.AuditAccessInput) == [
        "actor",
        "access_kind",
        "object_type",
        "object_id",
        "reason",
        "case_id",
        "details",
    ]


def test_the_contract_exceptions_exist_and_are_exceptions() -> None:
    for exception in (
        staff_credentials.StaffEmailTaken,
        staff_credentials.StaffCredentialsNotFound,
        phone_challenge.PhoneChallengeNoPhone,
        phone_challenge.PhoneChallengeExpired,
        phone_challenge.PhoneChallengeDeliveryFailed,
    ):
        assert issubclass(exception, Exception)
