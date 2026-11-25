"""Sign-in code generation and hashing (auth.md §2.5)."""

import hmac
import secrets

from app.common.rate_limit.hashing import hmac_sha256_hex
from app.modules.auth.domain.otp import OTP_CODE_LENGTH
from app.modules.auth.domain.services import OtpCodeHasher


def generate_otp_code() -> str:
    """A uniformly random 6-digit code from the `secrets` generator."""
    return f"{secrets.randbelow(10**OTP_CODE_LENGTH):0{OTP_CODE_LENGTH}d}"


class HmacOtpCodeHasher(OtpCodeHasher):
    def __init__(self, key: str) -> None:
        if not key:
            raise ValueError("the OTP HMAC key must not be empty")
        self._key = key.encode("utf-8")

    def hash(self, code: str) -> str:
        return hmac_sha256_hex(self._key, code)

    def matches(self, code: str, code_hash: str) -> bool:
        return hmac.compare_digest(self.hash(code), code_hash)
