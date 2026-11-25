"""`SignInWithProviderUseCase` with in-memory doubles (story 2-6)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.authorization.restriction import SessionScope
from app.common.contracts.sessions import SessionDevice
from app.modules.auth.application.dto import RegistrationRequiredDto, SignedInDto
from app.modules.auth.application.use_cases.sign_in_with_provider import (
    SignInWithProviderUseCase,
)
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    ProviderNotAvailableOnPlatformError,
    ProviderTokenInvalidError,
)
from app.modules.auth.domain.interfaces.integrations import VerifiedProviderIdentity
from app.modules.auth.domain.rules.registration import REGISTRATION_TOKEN_TTL
from app.modules.auth.infrastructure.integrations.opaque_registration_token_generator import (
    OpaqueRegistrationTokenGenerator,
)
from tests.auth.application.test_verify_sms_code import (
    NOW,
    RegistrationStoreSpy,
    SessionServiceSpy,
    run_async,
)
from tests.auth.fakes import (
    AccountReaderStub,
    ConsentReaderStub,
    InMemoryAuthRepository,
    UnitOfWorkSpy,
    account,
)

SUBJECT = "synthetic-provider-subject"
EMAIL = "synthetic@privaterelay.appleid.com"
IOS = SessionDevice(platform="ios", device_label="iPhone 15", app_version="1.0.0")
WEB = SessionDevice(platform="web", device_label="Chrome on macOS", app_version=None)
ANDROID = SessionDevice(platform="android", device_label="Pixel 9", app_version="1.0.0")


class VerifierSpy:
    def __init__(self, *, email: str | None = EMAIL, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.email = email
        self.error = error

    async def verify(self, token: str, **kwargs: Any) -> VerifiedProviderIdentity:
        self.calls.append((token, kwargs))
        if self.error is not None:
            raise self.error
        return VerifiedProviderIdentity(subject=SUBJECT, email=self.email)


class Harness:
    def __init__(self, *accounts: Any, email: str | None = EMAIL) -> None:
        self.apple = VerifierSpy(email=email)
        self.google = VerifierSpy(email=email)
        self.repository = InMemoryAuthRepository()
        self.accounts = AccountReaderStub(*accounts)
        self.consents = ConsentReaderStub()
        self.sessions = SessionServiceSpy(self.accounts)
        self.registrations = RegistrationStoreSpy()
        self.tokens = OpaqueRegistrationTokenGenerator()
        self.unit_of_work = UnitOfWorkSpy()

    def bind(self, provider: str, user_id: UUID) -> None:
        self.repository.identities[(provider, SUBJECT)] = (user_id, None, NOW)

    def use_case(self) -> SignInWithProviderUseCase:
        return SignInWithProviderUseCase(
            self.apple,
            self.google,
            self.repository,  # type: ignore[arg-type]
            self.accounts,  # type: ignore[arg-type]
            self.consents,  # type: ignore[arg-type]
            self.sessions,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            self.registrations,
            self.tokens,
            self.unit_of_work,
            clock=lambda: NOW,
        )

    async def apple_sign_in(
        self, *, client_platform: str | None = "ios", device: SessionDevice = IOS
    ) -> Any:
        return await self.use_case().sign_in_with_apple(
            "synthetic-apple-token",
            "synthetic-raw-nonce-0123",
            client_platform=client_platform,
            device=device,
        )

    async def google_sign_in(
        self, *, client_platform: str | None = "web", device: SessionDevice = WEB
    ) -> Any:
        return await self.use_case().sign_in_with_google(
            "synthetic-google-token", client_platform=client_platform, device=device
        )


@pytest.mark.parametrize(
    ("client_platform", "device"),
    [("android", ANDROID), ("web", WEB), (None, IOS), ("ios", ANDROID), ("android", IOS)],
)
@run_async
async def test_apple_outside_ios_is_refused_before_verification(
    client_platform: str | None, device: SessionDevice
) -> None:
    harness = Harness()

    with pytest.raises(ProviderNotAvailableOnPlatformError) as raised:
        await harness.apple_sign_in(client_platform=client_platform, device=device)

    assert raised.value.code == "PROVIDER_NOT_AVAILABLE_ON_PLATFORM"
    assert harness.apple.calls == []
    assert harness.unit_of_work.commits == harness.unit_of_work.rollbacks == 0


@run_async
async def test_a_linked_apple_identity_signs_in() -> None:
    summary = account()
    harness = Harness(summary)
    harness.bind("apple", summary.user_id)

    result = await harness.apple_sign_in()

    assert isinstance(result, SignedInDto)
    assert result.user_id == summary.user_id
    assert result.session_scope is SessionScope.FULL
    assert harness.apple.calls == [
        ("synthetic-apple-token", {"raw_nonce": "synthetic-raw-nonce-0123"})
    ]
    assert harness.sessions.issued == [(summary.user_id, IOS)]
    assert harness.unit_of_work.commits == 1
    assert harness.registrations.saved == {}


@pytest.mark.parametrize("bound", ["none", "deleted", "missing_account"])
@run_async
async def test_an_unknown_apple_identity_gets_a_registration_token_with_the_email(
    bound: str,
) -> None:
    deleted = account(status="deleted")
    harness = Harness(deleted)
    if bound == "deleted":
        harness.bind("apple", deleted.user_id)
    elif bound == "missing_account":
        harness.bind("apple", uuid4())

    result = await harness.apple_sign_in()

    assert isinstance(result, RegistrationRequiredDto)
    assert result.identity_kind == "apple"
    assert result.registration_expires_at == NOW + REGISTRATION_TOKEN_TTL
    ((token_hash, stored),) = harness.registrations.saved.items()
    assert token_hash == harness.tokens.hash(result.registration_token)
    assert (stored.provider.value, stored.subject, stored.phone, stored.email) == (
        "apple",
        SUBJECT,
        None,
        EMAIL,
    )
    assert ("apple", SUBJECT) not in harness.repository.identities
    assert harness.sessions.issued == []
    assert harness.unit_of_work.commits == 1


@run_async
async def test_an_identity_of_another_provider_with_the_same_subject_is_not_used() -> None:
    summary = account()
    harness = Harness(summary)
    harness.bind("google", summary.user_id)

    result = await harness.apple_sign_in()

    assert isinstance(result, RegistrationRequiredDto)
    assert harness.sessions.issued == []


@pytest.mark.parametrize(
    ("client_platform", "device", "audience_platform"),
    [("web", WEB, "web"), ("android", ANDROID, "android"), ("ios", IOS, "ios"), (None, WEB, "web")],
)
@run_async
async def test_google_is_verified_with_the_platform_of_the_request(
    client_platform: str | None, device: SessionDevice, audience_platform: str
) -> None:
    summary = account()
    harness = Harness(summary)
    harness.bind("google", summary.user_id)

    result = await harness.google_sign_in(client_platform=client_platform, device=device)

    assert isinstance(result, SignedInDto)
    assert harness.google.calls == [("synthetic-google-token", {"platform": audience_platform})]
    assert harness.sessions.issued == [(summary.user_id, device)]


@run_async
async def test_an_unknown_google_identity_without_email_gets_a_registration_token() -> None:
    harness = Harness(email=None)

    result = await harness.google_sign_in()

    assert isinstance(result, RegistrationRequiredDto)
    assert result.identity_kind == "google"
    ((_, stored),) = harness.registrations.saved.items()
    assert (stored.provider.value, stored.email) == ("google", None)


@run_async
async def test_a_banned_linked_account_gets_a_restricted_session() -> None:
    summary = account(status="banned", reason="spam")
    harness = Harness(summary)
    harness.bind("google", summary.user_id)

    result = await harness.google_sign_in()

    assert isinstance(result, SignedInDto)
    assert result.session_scope is SessionScope.ACCOUNT_RESTRICTED
    assert result.account_restriction is not None
    assert result.account_restriction.status == "banned"


@run_async
async def test_a_deletion_pending_linked_account_is_refused_and_rolled_back() -> None:
    summary = account(status="deletion_requested")
    harness = Harness(summary)
    harness.bind("apple", summary.user_id)

    with pytest.raises(AccountDeletionPendingError):
        await harness.apple_sign_in()

    assert harness.unit_of_work.rollbacks == 1
    assert harness.unit_of_work.commits == 0


@run_async
async def test_a_verification_failure_touches_nothing() -> None:
    harness = Harness()
    harness.google.error = ProviderTokenInvalidError(provider="google", reason="audience")

    with pytest.raises(ProviderTokenInvalidError):
        await harness.google_sign_in()

    assert harness.unit_of_work.commits == harness.unit_of_work.rollbacks == 0
    assert harness.registrations.saved == {}


@run_async
async def test_a_database_failure_rolls_back_and_logs_without_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()

    async def broken(*_args: Any) -> UUID | None:
        raise ConnectionError("synthetic database failure")

    harness.repository.find_identity_user_id = broken  # type: ignore[method-assign]

    with pytest.raises(ConnectionError):
        await harness.apple_sign_in()

    assert harness.unit_of_work.rollbacks == 1
    assert any("provider_sign_in_failed" in r.getMessage() for r in caplog.records)
    assert "synthetic-apple-token" not in caplog.text
    assert EMAIL not in caplog.text


@pytest.mark.parametrize(
    ("client_platform", "device"), [("web", ANDROID), ("ios", WEB), ("android", IOS)]
)
@run_async
async def test_google_refuses_a_header_platform_that_differs_from_the_device(
    client_platform: str, device: SessionDevice
) -> None:
    harness = Harness()

    with pytest.raises(ProviderTokenInvalidError) as raised:
        await harness.google_sign_in(client_platform=client_platform, device=device)

    assert raised.value.log_context["reason"] == "platform_mismatch"
    assert harness.google.calls == []


@run_async
async def test_a_cancelled_sign_in_rolls_back_without_an_error_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()

    async def cancelled(*_args: Any) -> UUID | None:
        raise asyncio.CancelledError()

    harness.repository.find_identity_user_id = cancelled  # type: ignore[method-assign]

    with pytest.raises(asyncio.CancelledError):
        await harness.google_sign_in()

    assert harness.unit_of_work.rollbacks == 1
    assert "provider_sign_in_failed" not in caplog.text
