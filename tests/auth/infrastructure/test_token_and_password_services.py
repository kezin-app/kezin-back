import asyncio
import hashlib
import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage
from uuid import uuid4

import jwt
import pytest

from app.common.exceptions.base import ApplicationError
from app.modules.auth.domain.exceptions import InvalidTokenError, TokenExpiredError
from app.modules.auth.domain.interfaces.integrations import AccessTokenPayload
from app.modules.auth.infrastructure.integrations.bcrypt_password_hasher import BcryptPasswordHasher
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from app.modules.auth.infrastructure.integrations.secure_otp_code_provider import (
    SecureOtpCodeProvider,
)
from app.modules.auth.infrastructure.integrations.smtp_email_otp_code_provider import (
    SmtpEmailOtpCodeProvider,
)

SECRET = "synthetic-test-secret-at-least-32-bytes"


def _service(minutes: int = 15) -> JwtAccessTokenSigner:
    return JwtAccessTokenSigner(secret=SECRET, algorithm="HS256", access_expire_minutes=minutes)


def test_jwt_token_service_signs_exactly_the_contract_claims() -> None:
    user_id = uuid4()
    session_id = uuid4()
    service = _service()

    signed = service.create_access_token(
        AccessTokenPayload(
            user_id=user_id,
            session_id=session_id,
            kind="app",
            role="admin",
            scope="account_restricted",
            authorization_version=3,
        )
    )
    payload = service.decode_access_token(signed.token)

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
def test_jwt_token_service_rejects_invalid_tokens(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        _service().decode_access_token(token)


def test_jwt_token_service_reports_an_expired_token() -> None:
    token = jwt.encode({"sub": "x", "iat": 1, "exp": 2}, SECRET)

    with pytest.raises(TokenExpiredError):
        _service().decode_access_token(token)


def test_jwt_token_service_refuses_a_lifetime_under_a_minute() -> None:
    with pytest.raises(ValueError, match="at least one minute"):
        _service(0)


def test_refresh_tokens_are_random_and_stored_as_sha256() -> None:
    service = OpaqueRefreshTokenGenerator()

    first = service.generate()
    second = service.generate()

    assert first != second
    assert len(first) >= 43
    assert service.hash(first) == hashlib.sha256(first.encode()).hexdigest()
    assert len(service.hash(first)) == 64
    assert service.hash(first) != service.hash(second)


def test_password_hasher_verifies_otp_hashes() -> None:
    hasher = BcryptPasswordHasher()

    otp_hash = hasher.hash_otp("000000")

    assert hasher.verify_otp("000000", otp_hash)
    assert not hasher.verify_otp("111111", otp_hash)


def test_secure_otp_code_provider_returns_six_digits() -> None:
    code = SecureOtpCodeProvider().generate_otp_code()

    assert len(code) == 6
    assert code.isdigit()


def test_email_otp_provider_sends_code_through_smtp(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict[str, object] = {}

    class SmtpSpy:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            sent["host"] = host
            sent["port"] = port
            sent["timeout"] = timeout

        def __enter__(self) -> SmtpSpy:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def starttls(self, *, context: object) -> None:
            sent["starttls"] = context is not None

        def login(self, username: str, password: str) -> None:
            sent["username"] = username
            sent["password"] = password

        def send_message(self, message: object) -> None:
            sent["message"] = message

    monkeypatch.setattr(
        "app.modules.auth.infrastructure.integrations.smtp_email_otp_code_provider.smtplib.SMTP",
        SmtpSpy,
    )
    provider = SmtpEmailOtpCodeProvider(
        host="smtp.example.com",
        port=587,
        username="smtp-user",
        password="smtp-password",
        sender_email="no-reply@example.com",
        sender_name="Mobile App",
        use_tls=True,
        use_ssl=False,
    )

    asyncio.run(
        provider.send_otp_code(email="user@example.com", code="123456", expires_in_seconds=600)
    )

    assert sent["host"] == "smtp.example.com"
    assert sent["port"] == 587
    assert sent["username"] == "smtp-user"
    assert sent["password"] == "smtp-password"
    assert sent["starttls"] is True
    message = sent["message"]
    assert isinstance(message, EmailMessage)
    assert "123456" in message.get_content()


def test_email_otp_provider_wraps_smtp_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    class SmtpFailure:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            raise smtplib.SMTPServerDisconnected("connection timed out")

    monkeypatch.setattr(
        "app.modules.auth.infrastructure.integrations.smtp_email_otp_code_provider.smtplib.SMTP",
        SmtpFailure,
    )
    provider = SmtpEmailOtpCodeProvider(
        host="smtp.example.com",
        port=587,
        username="smtp-user",
        password="smtp-password",
        sender_email="no-reply@example.com",
        sender_name="Mobile App",
        use_tls=True,
        use_ssl=False,
    )

    with pytest.raises(ApplicationError) as exc_info:
        asyncio.run(
            provider.send_otp_code(email="user@example.com", code="123456", expires_in_seconds=600)
        )

    assert exc_info.value.code == "OTP_DELIVERY_FAILED"


def test_email_otp_provider_maps_rejected_recipient_to_client_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RejectedRecipientSmtp:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

        def starttls(self, *, context) -> None:
            pass

        def login(self, username: str, password: str) -> None:
            pass

        def send_message(self, _message: EmailMessage) -> None:
            raise smtplib.SMTPRecipientsRefused(
                {"missing@example.com": (550, b"recipient verification failed")}
            )

    monkeypatch.setattr(
        "app.modules.auth.infrastructure.integrations.smtp_email_otp_code_provider.smtplib.SMTP",
        RejectedRecipientSmtp,
    )
    provider = SmtpEmailOtpCodeProvider(
        host="smtp.example.com",
        port=587,
        username="smtp-user",
        password="smtp-password",
        sender_email="no-reply@example.com",
        sender_name="Mobile App",
        use_tls=True,
        use_ssl=False,
    )

    with pytest.raises(ApplicationError) as exc_info:
        asyncio.run(
            provider.send_otp_code(
                email="missing@example.com",
                code="123456",
                expires_in_seconds=600,
            )
        )

    assert exc_info.value.code == "OTP_RECIPIENT_REJECTED"
    assert exc_info.value.details == {
        "type": "inline",
        "field_errors": [
            {
                "field_name": "email",
                "message": "otp_recipient_rejected",
            }
        ],
    }
