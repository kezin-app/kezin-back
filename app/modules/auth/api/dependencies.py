from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore, AuthorizationIdentityRepository
from app.common.contracts.account_merge import AccountMergeService
from app.common.contracts.accounts import AccountReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.people import PersonReader
from app.common.contracts.sessions import SessionService
from app.common.events.outbox import EventOutbox
from app.common.integrations.sms import SmsProvider
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_access_state_store,
    get_access_token_signer,
    get_account_merge_service,
    get_account_reader,
    get_auth_repository,
    get_authorization_identity_repository,
    get_consent_status_reader,
    get_event_outbox,
    get_person_reader,
    get_refresh_token_generator,
    get_registration_token_store,
    get_session_service,
    get_sms_provider,
)
from app.core.redis import get_redis
from app.core.security import get_identifier_hasher
from app.modules.auth.application.use_cases.confirm_account_link import ConfirmAccountLinkUseCase
from app.modules.auth.application.use_cases.list_sessions import ListSessionsUseCase
from app.modules.auth.application.use_cases.login_user import LoginUserUseCase
from app.modules.auth.application.use_cases.refresh_token import RefreshTokenUseCase
from app.modules.auth.application.use_cases.request_phone_verification_code import (
    RequestPhoneVerificationCodeUseCase,
)
from app.modules.auth.application.use_cases.request_sms_code import RequestSmsCodeUseCase
from app.modules.auth.application.use_cases.revoke_session import RevokeSessionUseCase
from app.modules.auth.application.use_cases.sign_in_with_provider import (
    SignInWithProviderUseCase,
)
from app.modules.auth.application.use_cases.sign_out import SignOutUseCase
from app.modules.auth.application.use_cases.update_device_notifications import (
    UpdateDeviceNotificationsUseCase,
)
from app.modules.auth.application.use_cases.verify_email import VerifyEmailUseCase
from app.modules.auth.application.use_cases.verify_phone import VerifyPhoneUseCase
from app.modules.auth.application.use_cases.verify_sms_code import VerifySmsCodeUseCase
from app.modules.auth.domain.interfaces.integrations import (
    AccessTokenSigner,
    AppleTokenVerifier,
    GoogleTokenVerifier,
    LinkTokenGenerator,
    OtpCodeHasher,
    OtpCodeProvider,
    PasswordHasher,
    RefreshTokenGenerator,
    RegistrationTokenGenerator,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import (
    AccountLinkStore,
    LoginRequestStore,
    OtpStore,
    RegistrationTokenStore,
)
from app.modules.auth.infrastructure.integrations.apple_identity_token_verifier import (
    AppleIdentityTokenVerifier,
)
from app.modules.auth.infrastructure.integrations.bcrypt_password_hasher import BcryptPasswordHasher
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks
from app.modules.auth.infrastructure.integrations.google_id_token_verifier import (
    GoogleIdTokenVerifier,
)
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from app.modules.auth.infrastructure.integrations.http_jwks_fetcher import (
    APPLE_JWKS_URL,
    GOOGLE_JWKS_URL,
    HttpJwksFetcher,
)
from app.modules.auth.infrastructure.integrations.opaque_link_token_generator import (
    OpaqueLinkTokenGenerator,
)
from app.modules.auth.infrastructure.integrations.opaque_registration_token_generator import (
    OpaqueRegistrationTokenGenerator,
)
from app.modules.auth.infrastructure.integrations.secrets_otp_code_generator import (
    generate_otp_code,
)
from app.modules.auth.infrastructure.integrations.secure_otp_code_provider import (
    SecureOtpCodeProvider,
)
from app.modules.auth.infrastructure.integrations.smtp_email_otp_code_provider import (
    SmtpEmailOtpCodeProvider,
)
from app.modules.auth.infrastructure.redis.redis_account_link_store import RedisAccountLinkStore
from app.modules.auth.infrastructure.redis.redis_login_request_store import RedisLoginRequestStore
from app.modules.auth.infrastructure.redis.redis_otp_store import RedisOtpStore


def get_login_request_store(redis: Redis = Depends(get_redis)) -> LoginRequestStore:
    return RedisLoginRequestStore(redis)


def get_otp_store(
    redis: Redis = Depends(get_redis),
    identifiers: IdentifierHasher = Depends(get_identifier_hasher),
) -> OtpStore:
    return RedisOtpStore(redis, identifiers)


def get_otp_code_hasher() -> OtpCodeHasher:
    return HmacOtpCodeHasher(get_settings().auth_otp_hmac_key)


def request_sms_code_use_case(
    otp_store: OtpStore = Depends(get_otp_store),
    code_hasher: OtpCodeHasher = Depends(get_otp_code_hasher),
    sms_provider: SmsProvider = Depends(get_sms_provider),
) -> RequestSmsCodeUseCase:
    settings = get_settings()
    return RequestSmsCodeUseCase(
        otp_store,
        code_hasher,
        sms_provider,
        code_generator=generate_otp_code,
        dev_otp_code=settings.dev_otp_code,
        autofill_domain=settings.sms_autofill_domain,
        android_app_hash=settings.sms_android_app_hash,
    )


def request_phone_verification_code_use_case(
    auth_repo: AuthRepository = Depends(get_auth_repository),
    otp_store: OtpStore = Depends(get_otp_store),
    code_hasher: OtpCodeHasher = Depends(get_otp_code_hasher),
    sms_provider: SmsProvider = Depends(get_sms_provider),
) -> RequestPhoneVerificationCodeUseCase:
    settings = get_settings()
    return RequestPhoneVerificationCodeUseCase(
        auth_repo,
        otp_store,
        code_hasher,
        sms_provider,
        code_generator=generate_otp_code,
        dev_otp_code=settings.dev_otp_code,
        autofill_domain=settings.sms_autofill_domain,
        android_app_hash=settings.sms_android_app_hash,
    )


def get_account_link_store(redis: Redis = Depends(get_redis)) -> AccountLinkStore:
    return RedisAccountLinkStore(redis)


def get_link_token_generator() -> LinkTokenGenerator:
    return OpaqueLinkTokenGenerator()


def verify_phone_use_case(
    session: AsyncSession = Depends(get_db),
    otp_store: OtpStore = Depends(get_otp_store),
    code_hasher: OtpCodeHasher = Depends(get_otp_code_hasher),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    account_reader: AccountReader = Depends(get_account_reader),
    person_reader: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    link_store: AccountLinkStore = Depends(get_account_link_store),
    link_tokens: LinkTokenGenerator = Depends(get_link_token_generator),
) -> VerifyPhoneUseCase:
    return VerifyPhoneUseCase(
        otp_store,
        code_hasher,
        auth_repo,
        account_reader,
        person_reader,
        outbox,
        link_store,
        link_tokens,
        SqlAlchemyUnitOfWork(session),
    )


def confirm_account_link_use_case(
    session: AsyncSession = Depends(get_db),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    account_reader: AccountReader = Depends(get_account_reader),
    account_merge: AccountMergeService = Depends(get_account_merge_service),
    consent_reader: ConsentStatusReader = Depends(get_consent_status_reader),
    session_service: SessionService = Depends(get_session_service),
    outbox: EventOutbox = Depends(get_event_outbox),
    link_store: AccountLinkStore = Depends(get_account_link_store),
    link_tokens: LinkTokenGenerator = Depends(get_link_token_generator),
) -> ConfirmAccountLinkUseCase:
    return ConfirmAccountLinkUseCase(
        auth_repo,
        account_reader,
        account_merge,
        consent_reader,
        session_service,
        session,
        outbox,
        link_store,
        link_tokens,
        SqlAlchemyUnitOfWork(session),
    )


def get_registration_token_generator() -> RegistrationTokenGenerator:
    return OpaqueRegistrationTokenGenerator()


def verify_sms_code_use_case(
    session: AsyncSession = Depends(get_db),
    otp_store: OtpStore = Depends(get_otp_store),
    code_hasher: OtpCodeHasher = Depends(get_otp_code_hasher),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    account_reader: AccountReader = Depends(get_account_reader),
    consent_reader: ConsentStatusReader = Depends(get_consent_status_reader),
    session_service: SessionService = Depends(get_session_service),
    registration_tokens: RegistrationTokenStore = Depends(get_registration_token_store),
    registration_token_generator: RegistrationTokenGenerator = Depends(
        get_registration_token_generator
    ),
) -> VerifySmsCodeUseCase:
    return VerifySmsCodeUseCase(
        otp_store,
        code_hasher,
        auth_repo,
        account_reader,
        consent_reader,
        session_service,
        session,
        registration_tokens,
        registration_token_generator,
        SqlAlchemyUnitOfWork(session),
    )


# Provider signing keys are cached per process, for as long as the provider's cache headers
# allow (BRQ-01 S4.1). Tests override these two dependencies with locally generated keys.
_APPLE_JWKS = CachedJwks("apple", HttpJwksFetcher(APPLE_JWKS_URL))
_GOOGLE_JWKS = CachedJwks("google", HttpJwksFetcher(GOOGLE_JWKS_URL))


def get_apple_jwks() -> CachedJwks:
    return _APPLE_JWKS


def get_google_jwks() -> CachedJwks:
    return _GOOGLE_JWKS


def get_apple_token_verifier(keys: CachedJwks = Depends(get_apple_jwks)) -> AppleTokenVerifier:
    return AppleIdentityTokenVerifier(keys, bundle_id=get_settings().apple_bundle_id)


def get_google_token_verifier(
    keys: CachedJwks = Depends(get_google_jwks),
) -> GoogleTokenVerifier:
    return GoogleIdTokenVerifier(keys, client_ids=get_settings().google_client_ids)


def sign_in_with_provider_use_case(
    session: AsyncSession = Depends(get_db),
    apple_verifier: AppleTokenVerifier = Depends(get_apple_token_verifier),
    google_verifier: GoogleTokenVerifier = Depends(get_google_token_verifier),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    account_reader: AccountReader = Depends(get_account_reader),
    consent_reader: ConsentStatusReader = Depends(get_consent_status_reader),
    session_service: SessionService = Depends(get_session_service),
    registration_tokens: RegistrationTokenStore = Depends(get_registration_token_store),
    registration_token_generator: RegistrationTokenGenerator = Depends(
        get_registration_token_generator
    ),
) -> SignInWithProviderUseCase:
    return SignInWithProviderUseCase(
        apple_verifier,
        google_verifier,
        auth_repo,
        account_reader,
        consent_reader,
        session_service,
        session,
        registration_tokens,
        registration_token_generator,
        SqlAlchemyUnitOfWork(session),
    )


def get_password_hasher() -> PasswordHasher:
    return BcryptPasswordHasher()


def get_otp_provider() -> OtpCodeProvider:
    settings = get_settings()
    if settings.otp_email_enabled:
        required = {
            "SMTP_HOST": settings.smtp_host,
            "SMTP_USERNAME": settings.smtp_username,
            "SMTP_PASSWORD": settings.smtp_password,
            "SMTP_SENDER_EMAIL": settings.smtp_sender_email,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            joined = ", ".join(missing)
            raise RuntimeError(f"Missing SMTP settings for OTP email delivery: {joined}")
        assert settings.smtp_host is not None
        assert settings.smtp_username is not None
        assert settings.smtp_password is not None
        assert settings.smtp_sender_email is not None
        return SmtpEmailOtpCodeProvider(
            host=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username,
            password=settings.smtp_password,
            sender_email=settings.smtp_sender_email,
            sender_name=settings.smtp_sender_name,
            use_tls=settings.smtp_use_tls,
            use_ssl=settings.smtp_use_ssl,
        )
    return SecureOtpCodeProvider()


def login_user_use_case(
    session: AsyncSession = Depends(get_db),
    login_request_store: LoginRequestStore = Depends(get_login_request_store),
    user_repo: AuthorizationIdentityRepository = Depends(get_authorization_identity_repository),
    password_hasher: PasswordHasher = Depends(get_password_hasher),
    otp_provider: OtpCodeProvider = Depends(get_otp_provider),
) -> LoginUserUseCase:
    settings = get_settings()
    return LoginUserUseCase(
        login_request_store,
        user_repo,
        password_hasher,
        otp_provider,
        SqlAlchemyUnitOfWork(session),
        otp_expire_seconds=settings.otp_expire_seconds,
        otp_max_attempts=settings.otp_max_attempts,
        dev_otp_code=settings.dev_otp_code,
    )


def verify_email_use_case(
    session: AsyncSession = Depends(get_db),
    login_request_store: LoginRequestStore = Depends(get_login_request_store),
    user_repo: AuthorizationIdentityRepository = Depends(get_authorization_identity_repository),
    session_service: SessionService = Depends(get_session_service),
    password_hasher: PasswordHasher = Depends(get_password_hasher),
) -> VerifyEmailUseCase:
    return VerifyEmailUseCase(
        login_request_store,
        user_repo,
        session_service,
        session,
        password_hasher,
        SqlAlchemyUnitOfWork(session),
        dev_otp_code=get_settings().dev_otp_code,
    )


def refresh_token_use_case(
    session: AsyncSession = Depends(get_db),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    account_reader: AccountReader = Depends(get_account_reader),
    consent_reader: ConsentStatusReader = Depends(get_consent_status_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    access_token_signer: AccessTokenSigner = Depends(get_access_token_signer),
    refresh_token_generator: RefreshTokenGenerator = Depends(get_refresh_token_generator),
    access_state_store: AccessStateStore = Depends(get_access_state_store),
) -> RefreshTokenUseCase:
    return RefreshTokenUseCase(
        auth_repo,
        account_reader,
        consent_reader,
        outbox,
        access_token_signer,
        refresh_token_generator,
        access_state_store,
        SqlAlchemyUnitOfWork(session),
        refresh_expire_days=get_settings().refresh_token_expire_days,
    )


def list_sessions_use_case(
    auth_repo: AuthRepository = Depends(get_auth_repository),
) -> ListSessionsUseCase:
    return ListSessionsUseCase(auth_repo)


def revoke_session_use_case(
    session: AsyncSession = Depends(get_db),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    outbox: EventOutbox = Depends(get_event_outbox),
    access_state_store: AccessStateStore = Depends(get_access_state_store),
) -> RevokeSessionUseCase:
    return RevokeSessionUseCase(
        auth_repo, outbox, access_state_store, SqlAlchemyUnitOfWork(session)
    )


def sign_out_use_case(
    session: AsyncSession = Depends(get_db),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    outbox: EventOutbox = Depends(get_event_outbox),
    access_state_store: AccessStateStore = Depends(get_access_state_store),
) -> SignOutUseCase:
    return SignOutUseCase(auth_repo, outbox, access_state_store, SqlAlchemyUnitOfWork(session))


def update_device_notifications_use_case(
    auth_repo: AuthRepository = Depends(get_auth_repository),
) -> UpdateDeviceNotificationsUseCase:
    return UpdateDeviceNotificationsUseCase(auth_repo)


LoginUserUseCaseDep = Annotated[LoginUserUseCase, Depends(login_user_use_case)]
VerifyEmailUseCaseDep = Annotated[VerifyEmailUseCase, Depends(verify_email_use_case)]
RequestSmsCodeUseCaseDep = Annotated[RequestSmsCodeUseCase, Depends(request_sms_code_use_case)]
VerifySmsCodeUseCaseDep = Annotated[VerifySmsCodeUseCase, Depends(verify_sms_code_use_case)]
SignInWithProviderUseCaseDep = Annotated[
    SignInWithProviderUseCase, Depends(sign_in_with_provider_use_case)
]
RequestPhoneVerificationCodeUseCaseDep = Annotated[
    RequestPhoneVerificationCodeUseCase, Depends(request_phone_verification_code_use_case)
]
VerifyPhoneUseCaseDep = Annotated[VerifyPhoneUseCase, Depends(verify_phone_use_case)]
ConfirmAccountLinkUseCaseDep = Annotated[
    ConfirmAccountLinkUseCase, Depends(confirm_account_link_use_case)
]
RefreshTokenUseCaseDep = Annotated[RefreshTokenUseCase, Depends(refresh_token_use_case)]
ListSessionsUseCaseDep = Annotated[ListSessionsUseCase, Depends(list_sessions_use_case)]
RevokeSessionUseCaseDep = Annotated[RevokeSessionUseCase, Depends(revoke_session_use_case)]
SignOutUseCaseDep = Annotated[SignOutUseCase, Depends(sign_out_use_case)]
UpdateDeviceNotificationsUseCaseDep = Annotated[
    UpdateDeviceNotificationsUseCase,
    Depends(update_device_notifications_use_case),
]
