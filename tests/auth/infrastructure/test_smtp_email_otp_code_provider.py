import asyncio
import smtplib
from email.message import EmailMessage

import pytest

from app.common.exceptions.base import ApplicationError
from app.modules.auth.infrastructure.integrations.smtp_email_otp_code_provider import (
    SmtpEmailOtpCodeProvider,
)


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
