"""Sign-in code generation (auth.md §2.5)."""

import secrets

from app.modules.auth.domain.rules.otp import OTP_CODE_LENGTH


def generate_otp_code() -> str:
    """A uniformly random 6-digit code from the `secrets` generator."""
    return f"{secrets.randbelow(10**OTP_CODE_LENGTH):0{OTP_CODE_LENGTH}d}"
