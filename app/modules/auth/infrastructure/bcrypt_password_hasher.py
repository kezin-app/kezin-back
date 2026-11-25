import secrets

import bcrypt

from app.modules.auth.domain.services import OtpCodeProvider, PasswordHasher


class BcryptPasswordHasher(PasswordHasher):
    def hash_otp(self, code: str) -> str:
        return bcrypt.hashpw(code.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def verify_otp(self, code: str, hashed: str) -> bool:
        try:
            return bcrypt.checkpw(code.encode("utf-8"), hashed.encode("utf-8"))
        except ValueError:
            return False


class SecureOtpCodeProvider(OtpCodeProvider):
    def generate_otp_code(self) -> str:
        return f"{secrets.randbelow(900_000) + 100_000:06d}"

    async def send_otp_code(self, *, email: str, code: str, expires_in_seconds: int) -> None:
        return None
