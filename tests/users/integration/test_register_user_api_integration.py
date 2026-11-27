"""`POST /v1/users/registration` against the stack (users story 3-3 I/O matrix).

Phone identities come from a real SMS sign-in with the dev OTP (the SMS provider is the only
fake); a provider identity gets its registration token the way the provider sign-in stores it.
"""

import logging
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.rate_limit.hashing import IdentifierHasher
from app.core.outbox.models import OutboxEventModel
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel
from app.modules.users.domain.rules.age import age_in_years, almaty_date
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserAgeReviewModel,
    UserConsentRecordModel,
    UserIdentityFlagModel,
    UserModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import SEED_CITY_ID, auth_headers, run_db_operation
from tests.sms_sign_in import SmsSignIn, discard_sms, provider_registration_token, restore_sms

pytestmark = pytest.mark.integration

ADULT = date(1994, 3, 12)
C1_DOCUMENTS = [
    {"document_type": "terms_of_service", "version": "1.0"},
    {"document_type": "privacy_policy", "version": "1.0"},
    {"document_type": "personal_data_consent", "version": "1.0"},
]
C5_DOCUMENT = {"document_type": "consent_c5_marketing", "version": "1.0"}
DEVICE = {"platform": "ios", "device_label": "Synthetic tablet"}
INSTANCE = "synthetic-registration-instance"


def _youngest_adult_date_of_birth() -> date:
    """The latest date of birth that is 18 today in Almaty. On 29 February, when that day does
    not exist 18 years back, it is 28 February (a 1 March birthday is still 17), matching
    `is_of_minimum_age`."""
    today = almaty_date(datetime.now(UTC))
    try:
        youngest = today.replace(year=today.year - 18)
    except ValueError:
        youngest = date(today.year - 18, 2, 28)
    assert age_in_years(youngest, today) == 18
    assert age_in_years(youngest + timedelta(days=1), today) == 17
    return youngest


@contextmanager
def _peer(client: TestClient, ip: str) -> Iterator[None]:
    """Send the client's requests from `ip` (the ASGI `client` address)."""
    transport: Any = client._transport
    original = transport.client
    transport.client = (ip, 5000)
    try:
        yield
    finally:
        transport.client = original


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture()
def sign_in(client: TestClient, integration_settings: Any) -> SmsSignIn:
    return SmsSignIn(client, integration_settings)


def _body(token: str, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "registration_token": token,
        "consents": {"c1_granted": True, "c5_granted": False, "documents": C1_DOCUMENTS},
        "date_of_birth": ADULT.isoformat(),
        "display_name": "  Synthetic Person  ",
        "interest_ids": [],
        "city_id": str(SEED_CITY_ID),
        "device": DEVICE,
    }
    body.update(changes)
    return body


def _register(
    client: TestClient,
    body: dict[str, Any],
    language: str = "kk",
    app_version: str = "2.1.0",
) -> httpx.Response:
    return client.post(
        "/v1/users/registration",
        headers={
            "Accept-Language": language,
            "X-App-Version": app_version,
            "X-Client-Instance": INSTANCE,
        },
        json=body,
    )


def _listed_sessions(client: TestClient, response: httpx.Response) -> list[dict[str, Any]]:
    access_token = response.json()["tokens"]["access_token"]
    sessions = client.get("/v1/auth/sessions", headers=auth_headers(access_token))
    assert sessions.status_code == 200, sessions.text
    return list(sessions.json()["items"])


def _query(statement: Any) -> list[Any]:
    async def run(session: Any) -> list[Any]:
        return list((await session.execute(statement)).scalars().all())

    return run_db_operation(run)


def _users() -> list[UserModel]:
    return _query(select(UserModel))


def _flags() -> list[UserIdentityFlagModel]:
    return _query(select(UserIdentityFlagModel))


def _reviews() -> list[UserAgeReviewModel]:
    return _query(select(UserAgeReviewModel))


def _events(name: str) -> list[OutboxEventModel]:
    return _query(select(OutboxEventModel).where(OutboxEventModel.name == name))


def _identity_hash(settings: Any, value: str) -> str:
    return IdentifierHasher(settings.auth_identifier_hmac_key).digest(value)


def _assert_registered(response: httpx.Response) -> UUID:
    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserRegistrationResponse")
    return UUID(body["user_id"])


def test_a_new_sms_identity_registers_and_its_session_works(
    client: TestClient, sign_in: SmsSignIn, caplog: pytest.LogCaptureFixture
) -> None:
    token = sign_in.registration_token()

    with caplog.at_level(logging.INFO):
        response = _register(client, _body(token))

    user_id = _assert_registered(response)
    tokens = response.json()["tokens"]
    assert tokens["token_type"] == "bearer"
    (listed,) = _listed_sessions(client, response)
    assert listed["is_current"] is True
    assert (listed["platform"], listed["device_label"], listed["app_version"]) == (
        "ios",
        "Synthetic tablet",
        "2.1.0",
    )

    (user,) = _users()
    assert user.id == user_id
    assert (user.role, user.status, user.display_name) == ("user", "active", "Synthetic Person")
    assert (user.date_of_birth, user.city_id, user.interest_ids) == (ADULT, SEED_CITY_ID, [])
    assert (user.interface_language, user.effective_language) == ("system", "kk")
    assert _query(select(UserAccountHoldModel)) == []
    (record,) = _query(select(UserConsentRecordModel))
    assert (record.user_id, record.consent_type, record.granted, record.method) == (
        user_id,
        "c1",
        True,
        "registration",
    )
    assert record.documents == C1_DOCUMENTS
    owners = _query(
        select(AuthIdentityModel.user_id).where(AuthIdentityModel.subject == sign_in.phone)
    )
    assert owners == [user_id]
    (registered,) = _events("users.user.registered")
    assert registered.payload["user_id"] == str(user_id)
    assert registered.payload["platform"] == "ios"
    (consent,) = _events("users.consent.changed")
    assert consent.payload["user_id"] == str(user_id)
    assert consent.payload["consent_type"] == "c1"
    assert consent.payload["granted"] is True
    assert consent.payload["documents"] == C1_DOCUMENTS
    assert consent.payload["method"] == "registration"
    assert datetime.fromisoformat(consent.payload["at"]) == record.recorded_at
    for secret in (token, ADULT.isoformat(), sign_in.phone):
        assert secret not in caplog.text


def test_c5_ticked_records_c5_with_its_version(client: TestClient, sign_in: SmsSignIn) -> None:
    consents = {"c1_granted": True, "c5_granted": True, "documents": [*C1_DOCUMENTS, C5_DOCUMENT]}

    _assert_registered(_register(client, _body(sign_in.registration_token(), consents=consents)))

    records = _query(select(UserConsentRecordModel).order_by(UserConsentRecordModel.consent_type))
    assert [(record.consent_type, record.documents) for record in records] == [
        ("c1", C1_DOCUMENTS),
        ("c5", [C5_DOCUMENT]),
    ]
    assert len(_events("users.consent.changed")) == 2


@pytest.mark.parametrize(
    ("changes", "status", "code"),
    [
        (
            {"consents": {"c1_granted": True, "c5_granted": False, "documents": C1_DOCUMENTS[:2]}},
            422,
            "CONSENT_REQUIRED",
        ),
        (
            {
                "consents": {
                    "c1_granted": True,
                    "c5_granted": False,
                    "documents": [
                        C1_DOCUMENTS[0],
                        {"document_type": "privacy_policy", "version": "0.9"},
                        C1_DOCUMENTS[2],
                    ],
                }
            },
            409,
            "DOCUMENT_VERSION_NOT_CURRENT",
        ),
        ({"display_name": " A "}, 422, "INVALID_DISPLAY_NAME"),
        ({"display_name": "A"}, 422, "INVALID_DISPLAY_NAME"),
        ({"display_name": "x" * 41}, 422, "INVALID_DISPLAY_NAME"),
        ({"interest_ids": [str(SEED_CITY_ID), str(SEED_CITY_ID)]}, 422, "VALIDATION_FAILED"),
        ({"city_id": str(uuid4())}, 422, "CATALOG_ITEM_INVALID"),
        ({"interest_ids": [str(uuid4())]}, 422, "CATALOG_ITEM_INVALID"),
        (
            {
                "consents": {
                    "c1_granted": True,
                    "c5_granted": False,
                    "documents": [*C1_DOCUMENTS, C5_DOCUMENT],
                }
            },
            422,
            "VALIDATION_FAILED",
        ),
        (
            {"consents": {"c1_granted": False, "c5_granted": False, "documents": C1_DOCUMENTS}},
            422,
            "VALIDATION_FAILED",
        ),
    ],
)
def test_an_input_error_leaves_the_token_usable(
    client: TestClient, sign_in: SmsSignIn, changes: dict[str, Any], status: int, code: str
) -> None:
    token = sign_in.registration_token()

    assert_error_response(
        _register(client, _body(token, **changes)), status=status, error_code=code
    )

    assert _users() == []
    _assert_registered(_register(client, _body(token)))


def test_a_padded_name_of_40_characters_registers_trimmed(
    client: TestClient, sign_in: SmsSignIn
) -> None:
    name = "N" * 40

    _assert_registered(
        _register(client, _body(sign_in.registration_token(), display_name=f"  {name}  "))
    )

    (user,) = _users()
    assert user.display_name == name


def test_an_app_version_over_32_characters_is_not_stored(
    client: TestClient, sign_in: SmsSignIn
) -> None:
    response = _register(client, _body(sign_in.registration_token()), app_version=f"1.0.{'9' * 40}")

    _assert_registered(response)
    (listed,) = _listed_sessions(client, response)
    assert listed["app_version"] is None


def test_an_error_is_localized_from_accept_language(client: TestClient, sign_in: SmsSignIn) -> None:
    response = _register(
        client, _body(sign_in.registration_token(), display_name=" A "), language="ru"
    )

    body = assert_error_response(response, status=422, error_code="INVALID_DISPLAY_NAME")
    assert body["message"] == "Имя должно содержать от 2 до 40 символов"
    assert body["details"]["field_errors"][0]["field_name"] == "display_name"


def test_someone_who_turns_18_today_registers(client: TestClient, sign_in: SmsSignIn) -> None:
    birthday = _youngest_adult_date_of_birth()

    _assert_registered(
        _register(client, _body(sign_in.registration_token(), date_of_birth=birthday.isoformat()))
    )


def test_one_day_short_of_18_is_refused_and_flagged_without_an_account(
    client: TestClient,
    sign_in: SmsSignIn,
    integration_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    minor = _youngest_adult_date_of_birth() + timedelta(days=1)
    token = sign_in.registration_token()
    before = datetime.now(UTC)

    with caplog.at_level(logging.INFO):
        response = _register(client, _body(token, date_of_birth=minor.isoformat()))

    assert_error_response(response, status=403, error_code="UNDER_MINIMUM_AGE")
    assert _users() == []
    (flag,) = _flags()
    assert flag.identity_hash == _identity_hash(integration_settings, sign_in.phone)
    assert (flag.reason, flag.first_date_of_birth, flag.user_id) == (
        "under_age_registration",
        minor,
        None,
    )
    assert before + timedelta(days=30) <= flag.flagged_until
    assert flag.flagged_until <= datetime.now(UTC) + timedelta(days=30)
    assert "registration_refused reason=UNDER_MINIMUM_AGE provider=phone" in caplog.text
    for secret in (token, minor.isoformat(), sign_in.phone, sign_in.phone[-7:]):
        assert secret not in caplog.text
    assert_error_response(
        _register(client, _body(token)), status=410, error_code="REGISTRATION_TOKEN_INVALID"
    )


def _flag_then_retry(
    client: TestClient, sign_in: SmsSignIn, retry_date_of_birth: date
) -> httpx.Response:
    minor = date(2012, 6, 1)
    refused = _register(
        client, _body(sign_in.registration_token(), date_of_birth=minor.isoformat())
    )
    assert_error_response(refused, status=403, error_code="UNDER_MINIMUM_AGE")
    return _register(
        client,
        _body(sign_in.registration_token(), date_of_birth=retry_date_of_birth.isoformat()),
    )


def test_a_retry_with_another_date_is_blocked_and_queued_for_a_moderator(
    client: TestClient, sign_in: SmsSignIn
) -> None:
    response = _flag_then_retry(client, sign_in, ADULT)

    body = assert_error_response(response, status=403, error_code="REGISTRATION_BLOCKED")
    (flag,) = _flags()
    assert datetime.fromisoformat(body["details"]["retry_at"]) == flag.flagged_until
    (review,) = _reviews()
    assert (review.flag_id, review.identity_hash, review.attempted_date_of_birth) == (
        flag.id,
        flag.identity_hash,
        ADULT,
    )
    assert review.status == "open"
    (queued,) = _events("users.age_review.queued")
    assert queued.payload["review_id"] == str(review.id)
    assert _users() == []


def test_a_retry_with_the_same_date_is_blocked_without_a_review(
    client: TestClient, sign_in: SmsSignIn
) -> None:
    response = _flag_then_retry(client, sign_in, date(2012, 6, 1))

    assert_error_response(response, status=403, error_code="REGISTRATION_BLOCKED")
    assert _reviews() == []
    assert _events("users.age_review.queued") == []
    assert len(_flags()) == 1


def test_a_repeated_date_under_open_review_queues_nothing_and_a_new_date_does(
    client: TestClient, sign_in: SmsSignIn
) -> None:
    first = _flag_then_retry(client, sign_in, ADULT)
    assert_error_response(first, status=403, error_code="REGISTRATION_BLOCKED")

    repeated = _register(
        client, _body(sign_in.registration_token(), date_of_birth=ADULT.isoformat())
    )
    assert_error_response(repeated, status=403, error_code="REGISTRATION_BLOCKED")
    assert [review.attempted_date_of_birth for review in _reviews()] == [ADULT]
    assert len(_events("users.age_review.queued")) == 1

    another = date(1990, 1, 2)
    newer = _register(
        client, _body(sign_in.registration_token(), date_of_birth=another.isoformat())
    )
    assert_error_response(newer, status=403, error_code="REGISTRATION_BLOCKED")
    assert sorted(review.attempted_date_of_birth for review in _reviews()) == [another, ADULT]
    assert len(_events("users.age_review.queued")) == 2


def test_a_reused_token_is_gone(client: TestClient, sign_in: SmsSignIn) -> None:
    token = sign_in.registration_token()
    _assert_registered(_register(client, _body(token)))

    response = _register(client, _body(token, display_name="Another Person"))

    assert_error_response(response, status=410, error_code="REGISTRATION_TOKEN_INVALID")
    assert len(_users()) == 1


def test_an_identity_bound_meanwhile_rolls_everything_back(
    client: TestClient, sign_in: SmsSignIn
) -> None:
    token = sign_in.registration_token()

    async def bind_elsewhere(session: Any) -> None:
        session.add(
            AuthIdentityModel(
                user_id=uuid4(),
                provider="phone",
                subject=sign_in.phone,
                verified_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(bind_elsewhere)

    response = _register(client, _body(token))

    assert_error_response(response, status=409, error_code="IDENTITY_ALREADY_REGISTERED")
    assert _users() == []
    assert _query(select(UserConsentRecordModel)) == []
    assert _events("users.user.registered") == []
    assert _events("auth.session.created") == []


def test_a_minor_apple_identity_flags_the_provider_subject_hash(
    client: TestClient, integration_settings: Any
) -> None:
    subject = f"synthetic-apple-{uuid4().hex}"
    token = provider_registration_token(integration_settings, AuthIdentityProvider.APPLE, subject)

    response = _register(client, _body(token, date_of_birth="2010-01-01"))

    assert_error_response(response, status=403, error_code="UNDER_MINIMUM_AGE")
    (flag,) = _flags()
    assert flag.identity_hash == _identity_hash(integration_settings, f"apple:{subject}")


def test_the_61st_request_in_a_minute_from_one_ip_is_rate_limited(client: TestClient) -> None:
    for attempt in range(60):
        response = client.post(
            "/v1/users/registration",
            headers={"X-Client-Instance": f"synthetic-instance-{attempt:08d}"},
            json={},
        )
        assert response.status_code == 422, response.text

    limited = client.post(
        "/v1/users/registration",
        headers={"X-Client-Instance": "synthetic-instance-last-one"},
        json={},
    )

    body = assert_error_response(limited, status=429, error_code="RATE_LIMITED")
    assert body["details"]["retry_at"]


def test_the_61st_request_in_a_minute_from_one_instance_is_rate_limited(
    client: TestClient,
) -> None:
    for index in range(60):
        with _peer(client, f"192.0.2.{index + 1}"):
            response = client.post(
                "/v1/users/registration", headers={"X-Client-Instance": INSTANCE}, json={}
            )
        assert response.status_code == 422, response.text

    with _peer(client, "198.51.100.7"):
        limited = client.post(
            "/v1/users/registration", headers={"X-Client-Instance": INSTANCE}, json={}
        )
        other_instance = client.post(
            "/v1/users/registration",
            headers={"X-Client-Instance": "synthetic-instance-another"},
            json={},
        )

    assert_error_response(limited, status=429, error_code="RATE_LIMITED")
    assert other_instance.status_code == 422, other_instance.text
