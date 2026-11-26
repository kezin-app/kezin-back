"""Auth implementation of the `RegistrationIdentityService` port
(`app/common/contracts/identity.py`)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.identity import (
    IdentityAlreadyBound,
    PendingIdentity,
    RegistrationIdentityService,
    RegistrationTokenInvalid,
)
from app.common.rate_limit.hashing import IdentifierHasher
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.interfaces.integrations import RegistrationTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import RegistrationTokenStore
from app.modules.auth.domain.rules.registration import PendingRegistration, identity_hash_input


@dataclass(frozen=True)
class _RedeemedIdentity(PendingIdentity):
    """The `PendingIdentity` that `consume_registration_token` returns.

    It also carries what `bind_identity` writes and the port's value type leaves out: the
    identity's subject (the provider `sub` of Apple and Google) and when it was verified. The
    caller sees a plain `PendingIdentity` and passes the same object back.
    """

    subject: str
    verified_at: datetime


def _pending_identity(
    registration: PendingRegistration, identifiers: IdentifierHasher
) -> _RedeemedIdentity:
    return _RedeemedIdentity(
        provider=registration.provider.value,
        identity_hash=identifiers.digest(
            identity_hash_input(registration.provider, registration.subject)
        ),
        phone_e164=registration.phone
        if registration.provider is AuthIdentityProvider.PHONE
        else None,
        email=registration.email,
        subject=registration.subject,
        verified_at=registration.verified_at,
    )


class AuthRegistrationIdentityService(RegistrationIdentityService):
    """Writing port (AD-3): works on the caller's `AsyncSession` and never commits.

    `consume_registration_token` redeems the token with one atomic GETDEL of
    `auth:registration:{token_hash}` (single use; spent even if the caller later rolls back,
    Q-E2-1) and raises `RegistrationTokenInvalid` for an unknown, used or expired token.
    `bind_identity` inserts the `auth_identities` row in the caller's transaction and raises
    `IdentityAlreadyBound` when the `(provider, subject)` already belongs to an account (a
    concurrent bind of the same identity waits for the other transaction). A Redis failure is
    DEPENDENCY_UNAVAILABLE. Emits nothing.
    """

    def __init__(
        self,
        *,
        repository_for: Callable[[AsyncSession], AuthRepository],
        tokens: RegistrationTokenStore,
        token_generator: RegistrationTokenGenerator,
        identifiers: IdentifierHasher,
    ) -> None:
        self._repository_for = repository_for
        self._tokens = tokens
        self._token_generator = token_generator
        self._identifiers = identifiers

    async def consume_registration_token(
        self, session: AsyncSession, token: str
    ) -> PendingIdentity:
        if not token:
            raise RegistrationTokenInvalid()
        registration = await self._tokens.take(self._token_generator.hash(token))
        if registration is None:
            raise RegistrationTokenInvalid()
        return _pending_identity(registration, self._identifiers)

    async def bind_identity(
        self, session: AsyncSession, user_id: UUID, identity: PendingIdentity
    ) -> None:
        if not isinstance(identity, _RedeemedIdentity):
            # Only a redeemed token proves the identity; anything else is a caller defect.
            raise TypeError("bind_identity takes the identity consume_registration_token returned")
        bound = await self._repository_for(session).add_identity(
            user_id=user_id,
            provider=AuthIdentityProvider(identity.provider),
            subject=identity.subject,
            email=identity.email,
            verified_at=identity.verified_at,
        )
        if not bound:
            raise IdentityAlreadyBound()
