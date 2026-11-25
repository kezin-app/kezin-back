import hashlib
import secrets

from app.modules.auth.domain.interfaces.integrations import RefreshTokenGenerator

REFRESH_TOKEN_BYTES = 32


class OpaqueRefreshTokenGenerator(RefreshTokenGenerator):
    """256-bit random URL-safe refresh tokens; `auth_sessions` keeps only the SHA-256 hex (D-10).

    A lookup by hash is an equality match on a unique index, so no secret is compared in
    variable time.
    """

    def generate(self) -> str:
        return secrets.token_urlsafe(REFRESH_TOKEN_BYTES)

    def hash(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
