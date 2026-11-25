import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import AccountReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.sessions import SessionDevice, SessionService
from app.common.exceptions.base import ApplicationError
from app.modules.auth.application.clock import Clock, utc_now
from app.modules.auth.application.dto import SignedInDto, SignInResultDto, UnitOfWork
from app.modules.auth.application.identity_sign_in import IdentitySignIn
from app.modules.auth.domain.enums import AuthIdentityProvider, ClientPlatform
from app.modules.auth.domain.exceptions import (
    ProviderNotAvailableOnPlatformError,
    ProviderTokenInvalidError,
)
from app.modules.auth.domain.repositories import AuthRepository, RegistrationTokenStore
from app.modules.auth.domain.services import (
    AppleTokenVerifier,
    GoogleTokenVerifier,
    RegistrationTokenService,
    VerifiedProviderIdentity,
)

logger = logging.getLogger(__name__)


class SignInWithProviderUseCase:
    """`auth_sign_in_with_apple` and `auth_sign_in_with_google` (auth.yaml; BRQ-01 S4.1–S4.2,
    S10.2, A19, A22, R5, R16, §5).

    Apple is refused outside iOS before its token is looked at (PROVIDER_NOT_AVAILABLE_ON_PLATFORM):
    both `X-Client-Platform` and the session device must be `ios`. Google is accepted on every
    platform, with the audience of the request's platform (`X-Client-Platform`, else the
    device's); a header that differs from the device platform is PROVIDER_TOKEN_INVALID. After verification the identity `(provider, sub)` signs in or gets a registration
    token exactly as the SMS sign-in (`IdentitySignIn`); the provider e-mail travels with the
    registration token and is stored on bind, never used to find an account (R5).
    """

    def __init__(
        self,
        apple_verifier: AppleTokenVerifier,
        google_verifier: GoogleTokenVerifier,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        consent_reader: ConsentStatusReader,
        session_service: SessionService,
        session: AsyncSession,
        registration_tokens: RegistrationTokenStore,
        registration_token_service: RegistrationTokenService,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._apple = apple_verifier
        self._google = google_verifier
        self._identity_sign_in = IdentitySignIn(
            auth_repository,
            account_reader,
            consent_reader,
            session_service,
            session,
            registration_tokens,
            registration_token_service,
            clock=clock,
        )
        self._unit_of_work = unit_of_work

    async def sign_in_with_apple(
        self,
        identity_token: str,
        raw_nonce: str,
        *,
        client_platform: str | None,
        device: SessionDevice,
    ) -> SignInResultDto:
        if client_platform != ClientPlatform.IOS or device.platform != ClientPlatform.IOS:
            raise ProviderNotAvailableOnPlatformError(
                provider=AuthIdentityProvider.APPLE.value, platform=client_platform
            )
        identity = await self._apple.verify(identity_token, raw_nonce=raw_nonce)
        return await self._sign_in(AuthIdentityProvider.APPLE, identity, device)

    async def sign_in_with_google(
        self, id_token: str, *, client_platform: str | None, device: SessionDevice
    ) -> SignInResultDto:
        if client_platform is not None and client_platform != device.platform:
            # The audience is checked for one platform; the session must not record another.
            raise ProviderTokenInvalidError(
                provider=AuthIdentityProvider.GOOGLE.value, reason="platform_mismatch"
            )
        platform = client_platform or device.platform
        identity = await self._google.verify(id_token, platform=platform)
        return await self._sign_in(AuthIdentityProvider.GOOGLE, identity, device)

    async def _sign_in(
        self,
        provider: AuthIdentityProvider,
        identity: VerifiedProviderIdentity,
        device: SessionDevice,
    ) -> SignInResultDto:
        try:
            result = await self._identity_sign_in.sign_in_or_register(
                provider=provider, subject=identity.subject, email=identity.email, device=device
            )
            await self._unit_of_work.commit()
        except BaseException as exc:
            if not isinstance(exc, (ApplicationError, asyncio.CancelledError)):
                logger.error(
                    "provider_sign_in_failed provider=%s error=%s",
                    provider.value,
                    type(exc).__name__,
                )
            await self._rollback_quietly(provider)
            raise
        if isinstance(result, SignedInDto):
            logger.info(
                "provider_signed_in provider=%s user_id=%s scope=%s platform=%s",
                provider.value,
                result.user_id,
                result.session_scope.value,
                device.platform,
            )
        else:
            logger.info(
                "provider_registration_required provider=%s platform=%s",
                provider.value,
                device.platform,
            )
        return result

    async def _rollback_quietly(self, provider: AuthIdentityProvider) -> None:
        """Roll back without letting a rollback failure hide the original error."""
        try:
            await self._unit_of_work.rollback()
        except BaseException:
            logger.error(
                "provider_sign_in_rollback_failed provider=%s", provider.value, exc_info=True
            )
