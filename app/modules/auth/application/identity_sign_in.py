"""Sign-in of a verified identity, shared by the SMS and the Apple / Google sign-in.

A verified identity `(provider, subject)` whose account exists and is not `deleted` signs in
through `SessionService` (scope from the account status; ACCOUNT_DELETION_PENDING for a
deletion-pending account; `auth.session.created`). Any other identity gets a 30-minute
single-use registration token (Q-E2-1) after the stale identity of a deleted or missing account
is deleted in the caller's transaction (auth.md §2.1). Accounts are found only by the identity
itself, never by e-mail (BRQ-01 R5). The caller commits.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.restriction import SessionScope
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.sessions import SessionDevice, SessionService
from app.modules.auth.application.clock import Clock, utc_now
from app.modules.auth.application.dto import (
    RegistrationRequiredDto,
    SessionTokensDto,
    SignedInDto,
    SignInResultDto,
)
from app.modules.auth.application.sessions import account_restriction_for
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.registration import PendingRegistration
from app.modules.auth.domain.repositories import AuthRepository, RegistrationTokenStore
from app.modules.auth.domain.services import RegistrationTokenService


class AccountSignIn:
    """Opens an app session for an account that exists and is not `deleted` (SMS, Apple /
    Google and the account link of BRQ-01 A12): `SessionService.issue_session` (scope from the
    status, ACCOUNT_DELETION_PENDING for a deletion-pending account, `auth.session.created`),
    `consent_required` and `account_restriction`. The caller commits."""

    def __init__(
        self,
        consent_reader: ConsentStatusReader,
        session_service: SessionService,
        session: AsyncSession,
    ) -> None:
        self._consents = consent_reader
        self._sessions = session_service
        self._session = session

    async def sign_in(self, summary: AccountSummary, device: SessionDevice) -> SignedInDto:
        issued = await self._sessions.issue_session(self._session, summary.user_id, device)
        consent_required = await self._consents.has_pending_consents(summary.user_id)
        return SignedInDto(
            user_id=summary.user_id,
            tokens=SessionTokensDto(
                access_token=issued.access_token,
                refresh_token=issued.refresh_token,
                access_expires_at=issued.access_expires_at,
                refresh_expires_at=issued.refresh_expires_at,
            ),
            consent_required=consent_required,
            session_scope=SessionScope(issued.session_scope),
            account_restriction=account_restriction_for(summary),
        )


class IdentitySignIn:
    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        consent_reader: ConsentStatusReader,
        session_service: SessionService,
        session: AsyncSession,
        registration_tokens: RegistrationTokenStore,
        registration_token_service: RegistrationTokenService,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._account_sign_in = AccountSignIn(consent_reader, session_service, session)
        self._registrations = registration_tokens
        self._registration_tokens = registration_token_service
        self._clock = clock

    async def sign_in_or_register(
        self,
        *,
        provider: AuthIdentityProvider,
        subject: str,
        email: str | None,
        device: SessionDevice,
    ) -> SignInResultDto:
        user_id = await self._auth.find_identity_user_id(provider, subject)
        summary = await self._accounts.get_account_summary(user_id) if user_id is not None else None
        if summary is None or summary.status == "deleted":
            if user_id is not None:
                # The identity of an erased or missing account is stale (auth.md §2.1: it can
                # register again); it goes in this transaction, so the token can be bound.
                await self._auth.delete_identity(provider, subject)
            return await self._registration_required(provider, subject, email)
        return await self._account_sign_in.sign_in(summary, device)

    async def _registration_required(
        self, provider: AuthIdentityProvider, subject: str, email: str | None
    ) -> RegistrationRequiredDto:
        verified_at = self._clock()
        registration = PendingRegistration(
            provider=provider,
            subject=subject,
            phone=subject if provider is AuthIdentityProvider.PHONE else None,
            email=email,
            verified_at=verified_at,
        )
        token = self._registration_tokens.generate()
        await self._registrations.save(
            self._registration_tokens.hash(token), registration, now=verified_at
        )
        return RegistrationRequiredDto(
            registration_token=token,
            registration_expires_at=registration.expires_at,
            identity_kind=provider.value,
        )
