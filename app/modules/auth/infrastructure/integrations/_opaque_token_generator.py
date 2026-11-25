import hashlib
import secrets

REGISTRATION_TOKEN_BYTES = 32


class OpaqueTokenGenerator:
    """256-bit random URL-safe tokens (43 characters, within the contract's 32-128); Redis keeps
    only their SHA-256 hex."""

    def generate(self) -> str:
        return secrets.token_urlsafe(REGISTRATION_TOKEN_BYTES)

    def hash(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
