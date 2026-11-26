from app.modules.auth.infrastructure.integrations.secrets_otp_code_generator import (
    generate_otp_code,
)


def test_generated_codes_are_six_digits_with_leading_zeros_kept() -> None:
    codes = {generate_otp_code() for _ in range(2000)}

    assert all(len(code) == 6 and code.isdigit() for code in codes)
    assert any(code.startswith("0") for code in codes)
