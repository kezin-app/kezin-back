import bcrypt

from app.modules.auth.domain.interfaces.integrations import PasswordHasher


class BcryptPasswordHasher(PasswordHasher):
    def hash_otp(self, code: str) -> str:
        return bcrypt.hashpw(code.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def verify_otp(self, code: str, hashed: str) -> bool:
        try:
            return bcrypt.checkpw(code.encode("utf-8"), hashed.encode("utf-8"))
        except ValueError:
            return False
