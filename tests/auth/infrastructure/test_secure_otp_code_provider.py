from app.modules.auth.infrastructure.integrations.secure_otp_code_provider import (
    SecureOtpCodeProvider,
)


def test_secure_otp_code_provider_returns_six_digits() -> None:
    code = SecureOtpCodeProvider().generate_otp_code()

    assert len(code) == 6
    assert code.isdigit()
