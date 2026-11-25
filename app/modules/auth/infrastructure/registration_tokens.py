import hashlib
import secrets

from app.modules.auth.domain.services import RegistrationTokenService

REGISTRATION_TOKEN_BYTES = 32


class OpaqueRegistrationTokenService(RegistrationTokenService):
    """256-bit random URL-safe registration tokens (43 characters, within the contract's 32-128);
    Redis keeps only the SHA-256 hex (`auth:registration:{token_hash}`)."""

    def generate(self) -> str:
        return secrets.token_urlsafe(REGISTRATION_TOKEN_BYTES)

    def hash(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
