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


class AccessTokenSigner(Protocol):
    def create_access_token(self, payload: AccessTokenPayload) -> SignedAccessToken: ...

    def decode_access_token(self, token: str) -> dict[str, object]:
        """Check the signature and expiry; raise `TOKEN_EXPIRED` / `INVALID_TOKEN`."""
        ...


class RefreshTokenGenerator(Protocol):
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


class RegistrationTokenGenerator(Protocol):
    """Opaque, random, single-use registration tokens (32-128 characters, auth.yaml); only their
    SHA-256 is stored (`auth:registration:{token_hash}`)."""

    def generate(self) -> str: ...

    def hash(self, token: str) -> str: ...


class LinkTokenGenerator(Protocol):
    """Opaque, random, single-use link tokens of BRQ-01 A12 (32-128 characters, auth.yaml);
    only their SHA-256 is stored (`auth:link:{token_hash}`)."""

    def generate(self) -> str: ...

    def hash(self, token: str) -> str: ...


@dataclass(frozen=True, slots=True)
class VerifiedProviderIdentity:
    """What a verified Apple or Google identity token proves: the provider `sub` and the
    provider e-mail, if any (private, auth.md §2.1)."""

    subject: str
    email: str | None


class AppleTokenVerifier(Protocol):
    async def verify(self, identity_token: str, *, raw_nonce: str) -> VerifiedProviderIdentity:
        """Check the signature (Apple keys, RS256), `iss`, `aud` (the bundle id), `exp` and that
        the `nonce` claim is the SHA-256 hex of `raw_nonce`. Raise PROVIDER_TOKEN_INVALID, or
        PROVIDER_UNAVAILABLE when no valid key can be had."""
        ...


class GoogleTokenVerifier(Protocol):
    async def verify(self, id_token: str, *, platform: str) -> VerifiedProviderIdentity:
        """Check the signature (Google keys, RS256), `iss`, `aud` (the client id of `platform`)
        and `exp`. Raise PROVIDER_TOKEN_INVALID, or PROVIDER_UNAVAILABLE when no valid key can
        be had or the platform has no client id."""
        ...
