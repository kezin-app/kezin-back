"""Drive the SMS sign-in of a new number to `registration_required` (dev OTP), and hand out
registration tokens for provider identities, for tests of registration.

The SMS provider is the only fake: install `DiscardingSms` with `discard_sms(application)`.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.dependencies import get_sms_provider
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.rules.registration import PendingRegistration
from app.modules.auth.infrastructure.integrations.opaque_registration_token_generator import (
    OpaqueRegistrationTokenGenerator,
)
from app.modules.auth.infrastructure.redis._otp_entries import otp_resend_key
from app.modules.auth.infrastructure.redis.redis_registration_token_store import (
    RedisRegistrationTokenStore,
)

SIGN_IN_DEVICE = {"platform": "android", "device_label": "Synthetic phone"}
_WRONG_CODE = "999999"


class DiscardingSms:
    async def send(self, message: SmsMessage) -> SmsReceipt:
        return SmsReceipt(message_id="synthetic")


def discard_sms(application: Any) -> None:
    application.dependency_overrides[get_sms_provider] = DiscardingSms


def restore_sms(application: Any) -> None:
    application.dependency_overrides.pop(get_sms_provider, None)


class SmsSignIn:
    """One synthetic number and device signing in by SMS with the dev OTP."""

    def __init__(self, client: TestClient, settings: Any) -> None:
        if settings.dev_otp_code is None or settings.dev_otp_code == _WRONG_CODE:
            pytest.skip("SMS sign-in tests need DEV_OTP_CODE (not 999999)")
        self.client = client
        self.settings = settings
        self.code: str = settings.dev_otp_code
        self.phone = f"+7701{uuid4().int % 10**7:07d}"
        self.instance = f"synthetic-instance-{uuid4().hex[:16]}"

    def registration_token(self) -> str:
        """Requests a code and verifies it; the number must have no account. A repeated call
        lifts the resend wait first, so one number can sign in again at once."""
        self._lift_resend_wait()
        requested = self.client.post(
            "/v1/auth/sms-code",
            headers={"X-Client-Instance": self.instance},
            json={"phone": self.phone},
        )
        assert requested.status_code == 202, requested.text
        verified = self.client.post(
            "/v1/auth/sms-code/verify",
            headers={"X-Client-Instance": self.instance},
            json={
                "otp_request_id": requested.json()["otp_request_id"],
                "code": self.code,
                "device": SIGN_IN_DEVICE,
            },
        )
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["outcome"] == "registration_required", body
        return str(body["registration_token"])

    def _lift_resend_wait(self) -> None:
        phone_hmac = IdentifierHasher(self.settings.auth_identifier_hmac_key).digest(self.phone)

        async def delete() -> None:
            redis = Redis.from_url(self.settings.redis_url, decode_responses=False)
            try:
                await redis.delete(otp_resend_key(phone_hmac))
            finally:
                await redis.aclose()

        asyncio.run(delete())


def provider_registration_token(settings: Any, provider: AuthIdentityProvider, subject: str) -> str:
    """A registration token for an Apple or Google identity, stored the way the provider
    sign-in stores it (the provider tokens themselves are not part of registration)."""
    generator = OpaqueRegistrationTokenGenerator()
    token = generator.generate()
    now = datetime.now(UTC)

    async def save() -> None:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            await RedisRegistrationTokenStore(redis).save(
                generator.hash(token),
                PendingRegistration(
                    provider=provider, subject=subject, phone=None, email=None, verified_at=now
                ),
                now=now,
            )
        finally:
            await redis.aclose()

    asyncio.run(save())
    return token
