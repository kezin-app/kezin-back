import hashlib
import secrets

from app.modules.auth.domain.services import LinkTokenService, RegistrationTokenService

REGISTRATION_TOKEN_BYTES = 32


class _OpaqueTokenService:
    """256-bit random URL-safe tokens (43 characters, within the contract's 32-128); Redis keeps
    only their SHA-256 hex."""

    def generate(self) -> str:
        return secrets.token_urlsafe(REGISTRATION_TOKEN_BYTES)

    def hash(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()


class OpaqueRegistrationTokenService(_OpaqueTokenService, RegistrationTokenService):
    """Registration tokens (`auth:registration:{token_hash}`)."""


class OpaqueLinkTokenService(_OpaqueTokenService, LinkTokenService):
    """Account-link tokens of BRQ-01 A12 (`auth:link:{token_hash}`)."""
