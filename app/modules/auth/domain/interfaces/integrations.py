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


class SetupTokenGenerator(Protocol):
    """Opaque, random, single-use staff setup tokens (BRQ-13 4.3); only their SHA-256 is stored
    (`auth_staff_credentials.setup_token_hash`)."""

    def generate(self) -> str: ...

    def hash(self, token: str) -> str: ...


class StaffPasswordHasher(Protocol):
    """Salted, slow hashing of staff passwords (bcrypt, 12 characters to 72 bytes, D-10). The
    work runs off the event loop. A password and its hash are never logged."""

    async def hash(self, password: str) -> str: ...

    async def verify(self, password: str, password_hash: str | None) -> bool:
        """True when `password` matches `password_hash`. Without a hash (an unknown e-mail or an
        account without a password) the password is compared with a dummy hash of the same cost
        and the answer is False, so the time does not reveal the e-mail."""
        ...


class CommonPasswordProvider(Protocol):
    """The bundled offline list of common passwords (DEC-C6); no external call."""

    def is_common(self, password: str) -> bool: ...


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
