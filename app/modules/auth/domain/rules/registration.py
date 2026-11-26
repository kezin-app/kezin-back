"""Registration handoff (BRQ-01 S3.4, S4.2 -> S5; auth.md §2.5; Q-E2-1).

A verified phone or provider identity without an account gets an opaque, single-use
registration token valid 30 minutes (D-10). Redis keeps only the token's hash with the verified
identity; users redeems the token through `RegistrationIdentityService`.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.modules.auth.domain.enums import AuthIdentityProvider

REGISTRATION_TOKEN_TTL = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class PendingRegistration:
    """`auth:registration:{token_hash}`: the identity a registration token stands for.

    `subject` is the E.164 phone for `phone`, the provider `sub` otherwise; `phone` is set for
    `phone` only.
    """

    provider: AuthIdentityProvider
    subject: str
    phone: str | None
    email: str | None
    verified_at: datetime

    @property
    def expires_at(self) -> datetime:
        return self.verified_at + REGISTRATION_TOKEN_TTL


def identity_hash_input(provider: AuthIdentityProvider, subject: str) -> str:
    """The value whose HMAC is `PendingIdentity.identity_hash`: the phone itself for `phone`,
    `provider:subject` for Apple and Google (so a phone can never collide with a provider
    subject)."""
    if provider is AuthIdentityProvider.PHONE:
        return subject
    return f"{provider.value}:{subject}"
