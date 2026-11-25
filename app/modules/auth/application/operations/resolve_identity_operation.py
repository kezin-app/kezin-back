"""The account of a verified identity, shared by the SMS and the Apple / Google sign-in.

A verified identity `(provider, subject)` whose account exists and is not `deleted` resolves to
that account; the use case then signs it in through `sign_in_account`. Any other identity gets a
30-minute single-use registration token (Q-E2-1) after the stale identity of a deleted or missing
account is deleted in the caller's transaction (auth.md §2.1). Accounts are found only by the
identity itself, never by e-mail (BRQ-01 R5). The caller commits.
"""

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.modules.auth.application.dto import RegistrationRequiredDto
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.interfaces.integrations import RegistrationTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import RegistrationTokenStore
from app.modules.auth.domain.rules.registration import PendingRegistration


async def resolve_identity(
    auth_repository: AuthRepository,
    account_reader: AccountReader,
    registration_tokens: RegistrationTokenStore,
    registration_token_generator: RegistrationTokenGenerator,
    *,
    provider: AuthIdentityProvider,
    subject: str,
    email: str | None,
    clock: Clock = utc_now,
) -> AccountSummary | RegistrationRequiredDto:
    user_id = await auth_repository.find_identity_user_id(provider, subject)
    summary = await account_reader.get_account_summary(user_id) if user_id is not None else None
    if summary is None or summary.status == "deleted":
        if user_id is not None:
            # The identity of an erased or missing account is stale (auth.md §2.1: it can
            # register again); it goes in this transaction, so the token can be bound.
            await auth_repository.delete_identity(provider, subject)
        return await _registration_required(
            registration_tokens,
            registration_token_generator,
            provider=provider,
            subject=subject,
            email=email,
            clock=clock,
        )
    return summary


async def _registration_required(
    registration_tokens: RegistrationTokenStore,
    registration_token_generator: RegistrationTokenGenerator,
    *,
    provider: AuthIdentityProvider,
    subject: str,
    email: str | None,
    clock: Clock,
) -> RegistrationRequiredDto:
    verified_at = clock()
    registration = PendingRegistration(
        provider=provider,
        subject=subject,
        phone=subject if provider is AuthIdentityProvider.PHONE else None,
        email=email,
        verified_at=verified_at,
    )
    token = registration_token_generator.generate()
    await registration_tokens.save(
        registration_token_generator.hash(token), registration, now=verified_at
    )
    return RegistrationRequiredDto(
        registration_token=token,
        registration_expires_at=registration.expires_at,
        identity_kind=provider.value,
    )
