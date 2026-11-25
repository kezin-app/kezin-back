from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AccessTokenPayload:
    """The contract claims of an access token (auth.md §2.2) besides `iat` and `exp`."""

    user_id: UUID
    session_id: UUID
    kind: str
    role: str
    scope: str
    authorization_version: int


@dataclass(frozen=True, slots=True)
class SignedAccessToken:
    token: str
    expires_at: datetime


class TokenService(Protocol):
    def create_access_token(self, payload: AccessTokenPayload) -> SignedAccessToken: ...

    def decode_access_token(self, token: str) -> dict[str, object]:
        """Check the signature and expiry; raise `TOKEN_EXPIRED` / `INVALID_TOKEN`."""
        ...


class RefreshTokenService(Protocol):
    """Opaque, random, single-use refresh tokens; only their SHA-256 is stored (D-10)."""

    def generate(self) -> str: ...

    def hash(self, token: str) -> str: ...


class PasswordHasher(Protocol):
    def hash_otp(self, code: str) -> str: ...

    def verify_otp(self, code: str, hashed: str) -> bool: ...


class OtpCodeProvider(Protocol):
    def generate_otp_code(self) -> str: ...

    async def send_otp_code(self, *, email: str, code: str, expires_in_seconds: int) -> None: ...


class OtpCodeHasher(Protocol):
    """HMAC-SHA-256 of a sign-in code under a server key (`AUTH_OTP_HMAC_KEY`, auth.md §2.5)."""

    def hash(self, code: str) -> str: ...

    def matches(self, code: str, code_hash: str) -> bool:
        """Constant-time comparison of `code` with a stored hash."""
        ...


class RegistrationTokenService(Protocol):
    """Opaque, random, single-use registration tokens (32-128 characters, auth.yaml); only their
    SHA-256 is stored (`auth:registration:{token_hash}`)."""

    def generate(self) -> str: ...

    def hash(self, token: str) -> str: ...
