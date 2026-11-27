"""Phone verification and account link against the stack (story 2-7 I/O matrix; BRQ-01 S4.3,
A12, R5, R6, AC8).

The provisional account signs in with Google through `POST /v1/auth/google`, with tokens signed
by locally generated keys (`get_google_jwks` overridden); codes come from the dev OTP and the SMS
provider is the only other fake. Account A is seeded into `users` with a phone identity; the
link preview reads its `display_name` through the users `PersonReader`.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select, update

from app.common.contracts.identity import PhoneStatus
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.dependencies import (
    get_account_merge_service,
    get_consent_status_reader,
    get_sms_provider,
)
from app.core.outbox.models import OutboxEventModel
from app.modules.auth.api.dependencies import get_google_jwks
from app.modules.auth.infrastructure.integrations.cached_jwks import CachedJwks
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthSessionModel,
)
from app.modules.auth.infrastructure.redis._account_link_entries import link_key
from app.modules.auth.public.identity_reader import AuthIdentityReader
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.provider_keys import LocalProvider, google_claims, sign
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import app_profile_fields, auth_headers, run_db_operation

pytestmark = pytest.mark.integration

KID = "synthetic-kid-link"
WRONG_CODE = "999999"
WEB_DEVICE = {"platform": "web", "device_label": "Chrome on macOS"}
ANDROID_DEVICE = {"platform": "android", "device_label": "Pixel 9"}
OWNER_NAME = "Aigerim"
LINK_LOGGER = "app.modules.auth.application.use_cases.confirm_account_link"


class _DiscardingSms:
    async def send(self, message: SmsMessage) -> SmsReceipt:
        return SmsReceipt(message_id="synthetic")


@dataclass(frozen=True)
class SignedIn:
    user_id: UUID
    subject: str
    access_token: str


class Flow:
    """One Google account verifying one synthetic phone number."""

    def __init__(self, client: TestClient, settings: Any, google: LocalProvider) -> None:
        if settings.dev_otp_code is None or settings.dev_otp_code == WRONG_CODE:
            pytest.skip("Phone verification integration tests need DEV_OTP_CODE (not 999999)")
        self.client = client
        self.settings = settings
        self.google = google
        self.code: str = settings.dev_otp_code
        self.phone = f"+7702{uuid4().int % 10**7:07d}"
        self.instance = f"synthetic-instance-{uuid4().hex[:16]}"

    # --- seeding -----------------------------------------------------------------------------

    def seed_user(
        self,
        *,
        status: str = "active",
        identities: tuple[tuple[str, str], ...] = (),
        name: str | None = None,
    ) -> UUID:
        user_id = uuid4()
        now = datetime.now(UTC)

        async def command(session: Any) -> None:
            profile = app_profile_fields()
            if name is not None:
                profile["display_name"] = name
            session.add(
                UserModel(
                    **profile,
                    id=user_id,
                    email=f"{user_id.hex}@seed.invalid",
                    role="user",
                    status=status,
                    authorization_version=1,
                    is_verified=True,
                    created_at=now,
                )
            )
            await session.flush()
            for provider, subject in identities:
                session.add(
                    AuthIdentityModel(
                        user_id=user_id, provider=provider, subject=subject, verified_at=now
                    )
                )
            await session.commit()

        run_db_operation(command)
        return user_id

    def seed_owner(self, *, status: str = "active", google_subject: str | None = None) -> UUID:
        """Account A: owns the flow's phone (and a Google identity when given)."""
        identities: tuple[tuple[str, str], ...] = (("phone", self.phone),)
        if google_subject is not None:
            identities += (("google", google_subject),)
        return self.seed_user(status=status, identities=identities, name=OWNER_NAME)

    def google_account(self, *, phone: str | None = None) -> SignedIn:
        """A provisional Google account signed in on the web (with a phone when given)."""
        subject = str(uuid4().int)[:21]
        identities: tuple[tuple[str, str], ...] = (("google", subject),)
        if phone is not None:
            identities += (("phone", phone),)
        user_id = self.seed_user(identities=identities)
        token = sign(google_claims("web", sub=subject), kid=KID)
        response = self.client.post(
            "/v1/auth/google",
            headers={"X-Client-Instance": self.instance, "X-Client-Platform": "web"},
            json={"id_token": token, "device": WEB_DEVICE},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["user_id"] == str(user_id)
        return SignedIn(user_id, subject, body["tokens"]["access_token"])

    # --- operations --------------------------------------------------------------------------

    def request_code(
        self, user: SignedIn, *, instance: str | None = "default", language: str = "en"
    ) -> httpx.Response:
        headers = {**auth_headers(user.access_token), "Accept-Language": language}
        if instance is not None:
            headers["X-Client-Instance"] = self.instance if instance == "default" else instance
        return self.client.post(
            "/v1/auth/phone-verification/sms-code", headers=headers, json={"phone": self.phone}
        )

    def code_for(self, user: SignedIn) -> UUID:
        response = self.request_code(user)
        assert response.status_code == 202, response.text
        assert_matches_contract_schema(response.json(), "AuthSmsCodeResponse")
        return UUID(response.json()["otp_request_id"])

    def verify(
        self, user: SignedIn, otp_request_id: UUID, code: str | None = None
    ) -> httpx.Response:
        return self.client.post(
            "/v1/auth/phone-verification/verify",
            headers={**auth_headers(user.access_token), "Accept-Language": "en"},
            json={"otp_request_id": str(otp_request_id), "code": code or self.code},
        )

    def link_token_for(self, user: SignedIn) -> str:
        response = self.verify(user, self.code_for(user))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["outcome"] == "link_confirmation_required"
        return str(body["link_token"])

    def confirm(self, user: SignedIn, link_token: str, *, language: str = "en") -> httpx.Response:
        return self.client.post(
            "/v1/auth/phone-verification/confirm-link",
            headers={
                **auth_headers(user.access_token),
                "Accept-Language": language,
                "X-App-Version": "1.4.0",
                "X-Client-Platform": "android",
            },
            json={"link_token": link_token, "device": ANDROID_DEVICE},
        )

    def redis(self, operation: Any) -> Any:
        async def runner() -> Any:
            redis = Redis.from_url(self.settings.redis_url, decode_responses=False)
            try:
                return await operation(redis)
            finally:
                await redis.aclose()

        return asyncio.run(runner())


@pytest.fixture()
def flow(integration_client: TestClient, integration_settings: Any) -> Generator[Flow]:
    application: Any = integration_client.app
    google = LocalProvider(KID)
    keys = CachedJwks("google", google, clock=lambda: 1000.0)
    application.dependency_overrides[get_sms_provider] = _DiscardingSms
    application.dependency_overrides[get_google_jwks] = lambda: keys
    yield Flow(integration_client, integration_settings, google)
    application.dependency_overrides.pop(get_sms_provider, None)
    application.dependency_overrides.pop(get_google_jwks, None)


# --- state readers -----------------------------------------------------------------------------


def _identities(*user_ids: UUID) -> set[tuple[UUID, str, str]]:
    async def query(session: Any) -> set[tuple[UUID, str, str]]:
        result = await session.execute(
            select(
                AuthIdentityModel.user_id, AuthIdentityModel.provider, AuthIdentityModel.subject
            ).where(AuthIdentityModel.user_id.in_(user_ids))
        )
        return {(row.user_id, row.provider, row.subject) for row in result}

    return run_db_operation(query)


def _phone_owners(phone: str) -> list[UUID]:
    async def query(session: Any) -> list[UUID]:
        result = await session.execute(
            select(AuthIdentityModel.user_id).where(
                AuthIdentityModel.provider == "phone", AuthIdentityModel.subject == phone
            )
        )
        return list(result.scalars().all())

    return run_db_operation(query)


def _users(*user_ids: UUID) -> dict[UUID, tuple[str, int]]:
    async def query(session: Any) -> dict[UUID, tuple[str, int]]:
        result = await session.execute(
            select(UserModel.id, UserModel.status, UserModel.authorization_version).where(
                UserModel.id.in_(user_ids)
            )
        )
        return {row.id: (row.status, row.authorization_version) for row in result}

    return run_db_operation(query)


def _sessions(user_id: UUID) -> list[tuple[UUID, str | None]]:
    async def query(session: Any) -> list[tuple[UUID, str | None]]:
        result = await session.execute(
            select(AuthSessionModel.id, AuthSessionModel.revoke_reason)
            .where(AuthSessionModel.user_id == user_id)
            .order_by(AuthSessionModel.created_at)
        )
        return [(row.id, row.revoke_reason) for row in result]

    return run_db_operation(query)


def _events(name: str) -> list[dict[str, Any]]:
    async def query(session: Any) -> list[dict[str, Any]]:
        result = await session.execute(
            select(OutboxEventModel.payload).where(OutboxEventModel.name == name)
        )
        return [dict(payload) for payload in result.scalars()]

    return run_db_operation(query)


def _assert_nothing_secret_logged(caplog: pytest.LogCaptureFixture, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in caplog.text


# --- request code ------------------------------------------------------------------------------


def test_a_code_request_needs_a_signed_in_user_and_the_client_instance(flow: Flow) -> None:
    user = flow.google_account()

    anonymous = flow.client.post(
        "/v1/auth/phone-verification/sms-code",
        headers={"X-Client-Instance": flow.instance},
        json={"phone": flow.phone},
    )
    without_instance = flow.request_code(user, instance=None)
    bad_phone = flow.client.post(
        "/v1/auth/phone-verification/sms-code",
        headers={**auth_headers(user.access_token), "X-Client-Instance": flow.instance},
        json={"phone": "87020000000"},
    )

    assert_error_response(anonymous, status=401, error_code="INVALID_TOKEN")
    assert_error_response(without_instance, status=400, error_code="CLIENT_INSTANCE_REQUIRED")
    assert_error_response(bad_phone, status=422, error_code="INVALID_PHONE_NUMBER")


def test_the_code_request_shares_the_sign_in_resend_limit(flow: Flow) -> None:
    user = flow.google_account()
    flow.code_for(user)

    again = flow.request_code(user)

    body = assert_error_response(again, status=429, error_code="OTP_RESEND_TOO_EARLY")
    assert "retry_at" in body["details"]


# --- matrix ------------------------------------------------------------------------------------


def test_a_free_phone_is_verified_on_a_google_account(
    flow: Flow, integration_session_maker: Any, caplog: pytest.LogCaptureFixture
) -> None:
    user = flow.google_account()
    otp_request_id = flow.code_for(user)

    with caplog.at_level(logging.INFO):
        response = flow.verify(user, otp_request_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthPhoneVerificationResponse")
    assert body["outcome"] == "verified"
    assert set(body) == {"outcome", "phone_verified_at"}
    assert _phone_owners(flow.phone) == [user.user_id]
    (event,) = [e for e in _events("auth.phone.verified") if e["user_id"] == str(user.user_id)]
    assert datetime.fromisoformat(event["verified_at"]) == datetime.fromisoformat(
        body["phone_verified_at"]
    )
    _assert_nothing_secret_logged(caplog, flow.code, flow.phone)

    async def phone_state() -> tuple[Any, ...]:
        async with integration_session_maker() as session:
            reader = AuthIdentityReader(
                session, IdentifierHasher(flow.settings.auth_identifier_hmac_key)
            )
            return (
                await reader.get_phone_status([user.user_id]),
                await reader.get_sign_in_methods(user.user_id),
            )

    status, methods = asyncio.run(phone_state())
    assert status == {user.user_id: PhoneStatus(phone_verified=True, phone_e164=flow.phone)}
    assert methods == ("phone", "google")


def test_an_account_that_has_a_phone_is_refused(flow: Flow) -> None:
    user = flow.google_account(phone="+77029999999")

    request = flow.request_code(user, language="ru")
    verify = flow.verify(user, uuid4())

    body = assert_error_response(request, status=409, error_code="PHONE_ALREADY_VERIFIED")
    assert body["message"] == "Номер телефона для этого аккаунта уже подтверждён"
    assert_error_response(verify, status=409, error_code="PHONE_ALREADY_VERIFIED")


def test_an_owned_phone_needs_confirmation_and_shows_only_the_person_reference(
    flow: Flow, caplog: pytest.LogCaptureFixture
) -> None:
    owner = flow.seed_owner()
    user = flow.google_account()
    otp_request_id = flow.code_for(user)

    with caplog.at_level(logging.INFO):
        response = flow.verify(user, otp_request_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthPhoneVerificationResponse")
    assert body["outcome"] == "link_confirmation_required"
    assert body["existing_account"] == {
        "user_id": str(owner),
        "display_name": OWNER_NAME,
        "avatar": None,
        "is_deleted": False,
    }
    assert flow.phone not in response.text
    assert "@seed.invalid" not in response.text
    token = body["link_token"]
    expires_at = datetime.fromisoformat(body["link_expires_at"])
    assert expires_at <= datetime.now(UTC) + timedelta(minutes=10)
    assert expires_at > datetime.now(UTC) + timedelta(minutes=9)
    key = link_key(hashlib.sha256(token.encode()).hexdigest())
    raw, ttl = flow.redis(lambda redis: asyncio.gather(redis.get(key), redis.pttl(key)))
    assert 590_000 < ttl <= 600_000
    assert token not in raw.decode()
    assert json.loads(raw)["from_user_id"] == str(user.user_id)
    assert json.loads(raw)["to_user_id"] == str(owner)
    # Nothing changes yet.
    assert _phone_owners(flow.phone) == [owner]
    assert _identities(user.user_id) == {(user.user_id, "google", user.subject)}
    _assert_nothing_secret_logged(caplog, flow.code, flow.phone, token)


def test_the_link_preview_reads_the_users_display_name(flow: Flow) -> None:
    owner = flow.seed_owner()

    async def rename(session: Any) -> None:
        await session.execute(
            update(UserModel).where(UserModel.id == owner).values(display_name="Aigerim Renamed")
        )
        await session.commit()

    run_db_operation(rename)
    user = flow.google_account()

    response = flow.verify(user, flow.code_for(user))

    assert response.status_code == 200, response.text
    assert response.json()["existing_account"]["display_name"] == "Aigerim Renamed"


def test_confirm_signs_in_to_the_phone_account_and_leaves_one_account(
    flow: Flow, caplog: pytest.LogCaptureFixture
) -> None:
    owner = flow.seed_owner()
    user = flow.google_account()
    token = flow.link_token_for(user)
    ((provisional_session, _),) = _sessions(user.user_id)

    with caplog.at_level(logging.INFO):
        response = flow.confirm(user, token)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthTokensResponse")
    assert body["user_id"] == str(owner)
    assert body["session_scope"] == "full"
    assert body["account_restriction"] is None
    # BRQ-01 AC8: the Google identity belongs to A, the provisional account is closed, and no
    # second account exists for the phone.
    assert _identities(owner) == {(owner, "phone", flow.phone), (owner, "google", user.subject)}
    assert _identities(user.user_id) == set()
    assert _phone_owners(flow.phone) == [owner]
    assert _users(user.user_id)[user.user_id][0] == "deleted"
    assert _users(owner)[owner][0] == "active"
    assert _sessions(user.user_id) == [(provisional_session, "account_linked")]
    (owner_session, reason) = _sessions(owner)[0]
    assert reason is None
    revoked = [e for e in _events("auth.session.revoked") if e["user_id"] == str(user.user_id)]
    assert [(e["session_id"], e["reason"]) for e in revoked] == [
        (str(provisional_session), "account_linked")
    ]
    created = [e for e in _events("auth.session.created") if e["user_id"] == str(owner)]
    assert [(e["session_id"], e["platform"]) for e in created] == [(str(owner_session), "android")]
    (linked,) = _events("auth.identity.linked")
    assert (linked["user_id"], linked["provider"], linked["from_user_id"]) == (
        str(owner),
        "google",
        str(user.user_id),
    )
    _assert_nothing_secret_logged(caplog, token, flow.phone, body["tokens"]["refresh_token"])

    # The new session works for A; the provisional session is gone.
    sessions = flow.client.get(
        "/v1/auth/sessions", headers=auth_headers(body["tokens"]["access_token"])
    )
    assert sessions.status_code == 200, sessions.text
    old = flow.client.get("/v1/auth/sessions", headers=auth_headers(user.access_token))
    assert old.status_code == 401
    # The same Google account now signs in to A.
    again = flow.client.post(
        "/v1/auth/google",
        headers={"X-Client-Instance": flow.instance, "X-Client-Platform": "web"},
        json={
            "id_token": sign(google_claims("web", sub=user.subject), kid=KID),
            "device": WEB_DEVICE,
        },
    )
    assert again.status_code == 200, again.text
    assert again.json()["user_id"] == str(owner)


def test_confirm_into_a_banned_account_gives_a_restricted_session(flow: Flow) -> None:
    flow.seed_owner(status="banned")
    user = flow.google_account()

    response = flow.confirm(user, flow.link_token_for(user))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AuthTokensResponse")
    assert body["session_scope"] == "account_restricted"
    assert body["account_restriction"]["status"] == "banned"


def test_confirm_into_a_deletion_pending_account_is_refused(flow: Flow) -> None:
    owner = flow.seed_owner(status="deletion_requested")
    user = flow.google_account()
    token = flow.link_token_for(user)

    response = flow.confirm(user, token)

    assert_error_response(response, status=403, error_code="ACCOUNT_DELETION_PENDING")
    assert _identities(user.user_id) == {(user.user_id, "google", user.subject)}
    assert _users(owner, user.user_id)[user.user_id][0] == "active"


def test_an_expired_or_used_link_token_is_gone(flow: Flow) -> None:
    flow.seed_owner()
    user = flow.google_account()
    token = flow.link_token_for(user)
    key = link_key(hashlib.sha256(token.encode()).hexdigest())

    async def age_the_entry(redis: Redis) -> None:
        # The entry keeps its TTL; only the issue time moves back past 10 minutes.
        entry = json.loads(await redis.get(key))
        entry["issued_at"] = (datetime.now(UTC) - timedelta(minutes=10, seconds=1)).isoformat()
        await redis.set(key, json.dumps(entry), keepttl=True)

    flow.redis(age_the_entry)

    expired = flow.confirm(user, token, language="kk")
    used = flow.confirm(user, token)

    body = assert_error_response(expired, status=410, error_code="LINK_TOKEN_INVALID")
    assert body["message"] == "Растау уақыты өтіп кетті. Телефон нөмірін қайта растаңыз"
    assert_error_response(used, status=410, error_code="LINK_TOKEN_INVALID")
    assert _identities(user.user_id) == {(user.user_id, "google", user.subject)}


def test_a_link_token_issued_to_another_user_is_gone_and_logged(
    flow: Flow, caplog: pytest.LogCaptureFixture
) -> None:
    flow.seed_owner()
    holder = flow.google_account()
    token = flow.link_token_for(holder)
    intruder = flow.google_account()

    with caplog.at_level(logging.WARNING, logger=LINK_LOGGER):
        response = flow.confirm(intruder, token)

    assert_error_response(response, status=410, error_code="LINK_TOKEN_INVALID")
    assert any(
        record.levelno == logging.WARNING and "account_link_token_foreign" in record.getMessage()
        for record in caplog.records
    )
    assert _identities(intruder.user_id) == {(intruder.user_id, "google", intruder.subject)}
    assert _identities(holder.user_id) == {(holder.user_id, "google", holder.subject)}
    assert token not in caplog.text


def test_an_account_that_already_has_google_cannot_be_linked_and_nothing_changes(
    flow: Flow,
) -> None:
    owner = flow.seed_owner(google_subject=str(uuid4().int)[:21])
    user = flow.google_account()
    token = flow.link_token_for(user)
    before = (_identities(owner, user.user_id), _users(owner, user.user_id))

    response = flow.confirm(user, token)

    assert_error_response(response, status=409, error_code="ACCOUNT_LINK_NOT_ALLOWED")
    assert (_identities(owner, user.user_id), _users(owner, user.user_id)) == before
    assert [reason for _, reason in _sessions(user.user_id)] == [None]
    assert _events("auth.identity.linked") == []


class _FailingMerge:
    async def close_provisional_account(self, session: Any, user_id: UUID, into: UUID) -> None:
        raise RuntimeError("synthetic merge defect")


class _FailingConsents:
    async def has_pending_consents(self, user_id: UUID) -> bool:
        raise RuntimeError("synthetic consent reader defect")


@pytest.mark.parametrize(
    ("dependency", "failing"),
    [(get_account_merge_service, _FailingMerge), (get_consent_status_reader, _FailingConsents)],
    ids=["merge_raises", "fails_after_revoke_and_issue"],
)
def test_a_failure_inside_the_link_rolls_everything_back_and_spends_the_token(
    flow: Flow, caplog: pytest.LogCaptureFixture, dependency: Any, failing: Any
) -> None:
    owner = flow.seed_owner()
    user = flow.google_account()
    token = flow.link_token_for(user)
    before = (
        _identities(owner, user.user_id),
        _users(owner, user.user_id),
        _sessions(user.user_id),
        _sessions(owner),
    )
    application: Any = flow.client.app
    application.dependency_overrides[dependency] = failing
    try:
        with caplog.at_level(logging.ERROR, logger=LINK_LOGGER):
            response = flow.confirm(user, token)
    finally:
        application.dependency_overrides.pop(dependency, None)

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    after = (
        _identities(owner, user.user_id),
        _users(owner, user.user_id),
        _sessions(user.user_id),
        _sessions(owner),
    )
    assert after == before
    assert _events("auth.identity.linked") == []
    assert [e for e in _events("auth.session.created") if e["user_id"] == str(owner)] == []
    assert any("account_link_failed" in record.getMessage() for record in caplog.records)
    key = link_key(hashlib.sha256(token.encode()).hexdigest())
    assert not flow.redis(lambda redis: redis.exists(key))


def test_a_sign_in_code_cannot_verify_a_phone(flow: Flow) -> None:
    user = flow.google_account()
    sign_in = flow.client.post(
        "/v1/auth/sms-code",
        headers={"X-Client-Instance": flow.instance},
        json={"phone": flow.phone},
    )
    assert sign_in.status_code == 202, sign_in.text

    response = flow.verify(user, UUID(sign_in.json()["otp_request_id"]))

    assert_error_response(response, status=404, error_code="OTP_REQUEST_NOT_FOUND")
    assert _phone_owners(flow.phone) == []


def test_another_users_code_is_not_found_and_a_wrong_code_counts_attempts(flow: Flow) -> None:
    holder = flow.google_account()
    other = flow.google_account()
    otp_request_id = flow.code_for(holder)

    foreign = flow.verify(other, otp_request_id)
    wrong = flow.verify(holder, otp_request_id, WRONG_CODE)
    right = flow.verify(holder, otp_request_id)

    assert_error_response(foreign, status=404, error_code="OTP_REQUEST_NOT_FOUND")
    # The foreign attempt spent nothing: the wrong code leaves 2 of 3.
    body = assert_error_response(wrong, status=400, error_code="OTP_CODE_INVALID")
    assert body["details"]["attempts_left"] == 2
    assert right.status_code == 200, right.text
    assert _phone_owners(flow.phone) == [holder.user_id]


def test_a_phone_of_a_deleted_account_is_released_to_the_verifier(flow: Flow) -> None:
    flow.seed_owner(status="deleted")
    user = flow.google_account()

    response = flow.verify(user, flow.code_for(user))

    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "verified"
    assert _phone_owners(flow.phone) == [user.user_id]
