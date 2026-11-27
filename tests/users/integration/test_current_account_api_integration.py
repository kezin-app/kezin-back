"""`GET /v1/users/me` and `/v1/users/me/settings` against the stack, and the
`FeedPreferencesReader` and `AccountReader.get_languages` that read the stored settings (users
story 3-4 I/O matrix; BRQ-01 S4.3, S6, A22, R6; BRQ-02 S4, R11; BRQ-14 S1, AC1-AC3)."""

from collections.abc import Collection, Generator, Mapping
from dataclasses import replace
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.feed_preferences import FeedPreferences
from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersion
from app.core.dependencies import get_legal_document_version_reader
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.users.domain.enums import UserStatus
from app.modules.users.infrastructure.integrations.static_legal_document_version_reader import (
    StaticLegalDocumentVersionReader,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAcknowledgmentModel,
    UserModel,
)
from app.modules.users.public.account_reader import UsersAccountReader
from app.modules.users.public.feed_preferences_reader import UsersFeedPreferencesReader
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    SEED_CITY_ID,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.sms_sign_in import SmsSignIn, discard_sms, provider_registration_token, restore_sms
from tests.users.integration.test_register_user_api_integration import _body, _register

pytestmark = pytest.mark.integration

PARTICIPANT_DOCUMENTS = [
    {"document_type": "terms_of_service", "version": "1.0"},
    {"document_type": "community_rules", "version": "1.0"},
]
ORGANIZER_DOCUMENTS = [
    *PARTICIPANT_DOCUMENTS,
    {"document_type": "organizer_terms", "version": "1.0"},
]


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _registered(client: TestClient, token: str, language: str = "ru") -> tuple[UUID, str]:
    response = _register(client, _body(token), language=language)
    assert response.status_code == 201, response.text
    body = response.json()
    return UUID(body["user_id"]), str(body["tokens"]["access_token"])


def _headers(access_token: str, language: str | None = None) -> dict[str, str]:
    headers = auth_headers(access_token)
    if language is not None:
        headers["Accept-Language"] = language
    return headers


def _stored_languages(user_id: UUID) -> tuple[str, str, Any]:
    async def read(session: Any) -> tuple[str, str, Any]:
        row = (
            await session.execute(
                select(
                    UserModel.interface_language,
                    UserModel.effective_language,
                    UserModel.updated_at,
                ).where(UserModel.id == user_id)
            )
        ).one()
        return row.interface_language, row.effective_language, row.updated_at

    return run_db_operation(read)


def test_fresh_sms_account(client: TestClient, integration_settings: Any) -> None:
    sign_in = SmsSignIn(client, integration_settings)
    user_id, access_token = _registered(client, sign_in.registration_token(), language="kk")

    response = client.get("/v1/users/me", headers=_headers(access_token, "kk"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserAccountResponse")
    assert body["user_id"] == str(user_id)
    assert body["status"] == "active"
    assert body["display_name"] == "Synthetic Person"
    assert body["avatar"] is None
    assert body["phone"] == sign_in.phone
    assert body["phone_verified"] is True
    assert body["sign_in_methods"] == ["phone"]
    assert body["settings"] == {
        "interface_language": "system",
        "effective_language": "kk",
        "feed_mode": "personalized",
    }
    assert body["pending_consents"] == []
    assert body["is_commercial"] is False
    assert body["risk_acknowledgments"] == {
        "participant": {"is_current": False, "required_documents": PARTICIPANT_DOCUMENTS},
        "organizer": {"is_current": False, "required_documents": ORGANIZER_DOCUMENTS},
    }


def test_google_account_without_a_phone(client: TestClient, integration_settings: Any) -> None:
    token = provider_registration_token(
        integration_settings, AuthIdentityProvider.GOOGLE, "synthetic-google-subject-3-4"
    )
    _, access_token = _registered(client, token)

    body = client.get("/v1/users/me", headers=_headers(access_token)).json()

    assert (body["phone"], body["phone_verified"], body["sign_in_methods"]) == (
        None,
        False,
        ["google"],
    )


def test_banned_account_reads_its_state_in_a_restricted_session(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings, status=UserStatus.BANNED)

    response = client.get("/v1/users/me", headers=_headers(user.access_token))

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "UserAccountResponse")
    assert response.json()["status"] == "banned"
    assert_error_response(
        client.get("/v1/users/me/settings", headers=_headers(user.access_token)),
        status=403,
        error_code="ACCOUNT_BANNED",
    )


def test_device_language_change_is_stored_and_unchanged_language_is_not_written(
    client: TestClient, integration_settings: Any
) -> None:
    user_id, access_token = _registered(
        client, SmsSignIn(client, integration_settings).registration_token()
    )
    assert _stored_languages(user_id)[:2] == ("system", "ru")

    body = client.get("/v1/users/me", headers=_headers(access_token, "kk")).json()
    assert body["settings"]["effective_language"] == "kk"
    _, stored, updated_at = _stored_languages(user_id)
    assert stored == "kk"

    settings = client.get("/v1/users/me/settings", headers=_headers(access_token, "kk"))
    assert settings.status_code == 200
    assert_matches_contract_schema(settings.json(), "UserSettingsResponse")
    assert _stored_languages(user_id) == ("system", "kk", updated_at)


def test_unsupported_language_falls_back_to_russian(
    client: TestClient, integration_settings: Any
) -> None:
    user_id, access_token = _registered(
        client, SmsSignIn(client, integration_settings).registration_token(), language="en"
    )

    response = client.get("/v1/users/me/settings", headers=_headers(access_token, "de"))

    assert response.json()["effective_language"] == "ru"
    assert _stored_languages(user_id)[:2] == ("system", "ru")


def test_manual_choice_wins_over_later_requests_and_back_to_system_follows_them(
    client: TestClient,
    integration_settings: Any,
) -> None:
    user_id, access_token = _registered(
        client, SmsSignIn(client, integration_settings).registration_token()
    )

    manual = client.patch(
        "/v1/users/me/settings",
        headers=_headers(access_token, "kk"),
        json={"interface_language": "en"},
    )
    assert manual.status_code == 200, manual.text
    assert_matches_contract_schema(manual.json(), "UserSettingsResponse")
    assert (manual.json()["interface_language"], manual.json()["effective_language"]) == (
        "en",
        "en",
    )
    later = client.get("/v1/users/me", headers=_headers(access_token, "kk")).json()["settings"]
    assert (later["interface_language"], later["effective_language"]) == ("en", "en")

    def languages() -> Any:
        async def read(session: AsyncSession) -> Any:
            return dict(await UsersAccountReader(session).get_languages([user_id]))

        return run_db_operation(read)

    assert languages() == {user_id: "en"}

    system = client.patch(
        "/v1/users/me/settings",
        headers=_headers(access_token, "kk"),
        json={"interface_language": "system"},
    )
    assert (system.json()["interface_language"], system.json()["effective_language"]) == (
        "system",
        "kk",
    )
    assert languages() == {user_id: "kk"}


def test_feed_mode_is_read_by_the_feed_preferences_port(
    client: TestClient,
    integration_settings: Any,
) -> None:
    user_id, access_token = _registered(
        client, SmsSignIn(client, integration_settings).registration_token()
    )

    response = client.patch(
        "/v1/users/me/settings",
        headers=_headers(access_token),
        json={"feed_mode": "non_personalized"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["feed_mode"] == "non_personalized"

    async def read(session: AsyncSession) -> FeedPreferences:
        return await UsersFeedPreferencesReader(session).get_feed_preferences(user_id)

    assert run_db_operation(read) == FeedPreferences(
        mode="non_personalized", interest_ids=(), city_id=SEED_CITY_ID, district_id=None
    )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"interface_language": None},
        {"feed_mode": "chronological"},
        {"interface_language": "de"},
        {"feed_mode": "personalized", "theme": "dark"},
    ],
)
def test_invalid_patch_is_validation_failed(
    client: TestClient, integration_settings: Any, body: dict[str, Any]
) -> None:
    user = create_authenticated_user(client, integration_settings)

    response = client.patch("/v1/users/me/settings", headers=_headers(user.access_token), json=body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_settings_require_a_signed_in_user(client: TestClient) -> None:
    for response in (
        client.get("/v1/users/me/settings"),
        client.patch("/v1/users/me/settings", json={"feed_mode": "personalized"}),
    ):
        assert_error_response(response, status=401, error_code="INVALID_TOKEN")


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH"])
def test_template_preferences_routes_are_gone(
    client: TestClient, integration_settings: Any, method: str
) -> None:
    user = create_authenticated_user(client, integration_settings)

    response = client.request(
        method, "/v1/users/me/preferences", headers=_headers(user.access_token), json={}
    )

    assert_error_response(response, status=404, error_code="ROUTE_NOT_FOUND")


class PrivacyPolicyReconsent(StaticLegalDocumentVersionReader):
    """The interim reader, except that Privacy Policy 1.1 is current and requires re-consent."""

    async def get_current_versions(
        self, document_types: Collection[LegalDocumentType], language: str
    ) -> Mapping[str, LegalDocumentVersion]:
        versions = dict(await super().get_current_versions(document_types, language))
        if "privacy_policy" in versions:
            versions["privacy_policy"] = replace(
                versions["privacy_policy"], version="1.1", requires_reconsent=True
            )
        return versions

    async def get_reconsent_baselines(
        self, document_types: Collection[LegalDocumentType]
    ) -> Mapping[str, str]:
        return {"privacy_policy": "1.1"} if "privacy_policy" in document_types else {}


def test_pending_consent_and_current_acknowledgment_are_serialized(
    client: TestClient, integration_settings: Any
) -> None:
    user_id, access_token = _registered(
        client, SmsSignIn(client, integration_settings).registration_token()
    )

    async def acknowledge(session: AsyncSession) -> None:
        session.add(
            UserAcknowledgmentModel(
                user_id=user_id,
                type="participant",
                documents=PARTICIPANT_DOCUMENTS,
                documents_key="community_rules:1.0,terms_of_service:1.0",
            )
        )
        await session.commit()

    run_db_operation(acknowledge)
    client.app.dependency_overrides[get_legal_document_version_reader] = PrivacyPolicyReconsent
    try:
        response = client.get("/v1/users/me", headers=_headers(access_token, "en"))
    finally:
        client.app.dependency_overrides.pop(get_legal_document_version_reader, None)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserAccountResponse")
    assert body["pending_consents"] == [
        {
            "consent_type": "c1",
            "document": {"document_type": "privacy_policy", "version": "1.1"},
            "title": "privacy_policy",
            "effective_at": "2026-11-01T00:00:00+05:00",
            "document_id": str(uuid5(NAMESPACE_URL, "kezin:legal:privacy_policy:1.0")),
        }
    ]
    assert body["risk_acknowledgments"]["participant"] == {
        "is_current": True,
        "required_documents": PARTICIPANT_DOCUMENTS,
    }
    assert body["risk_acknowledgments"]["organizer"]["is_current"] is False


def test_banned_session_cannot_update_settings(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings, status=UserStatus.BANNED)
    before = _stored_languages(user.id)

    response = client.patch(
        "/v1/users/me/settings",
        headers=_headers(user.access_token, "kk"),
        json={"interface_language": "en", "feed_mode": "non_personalized"},
    )

    assert_error_response(response, status=403, error_code="ACCOUNT_BANNED")

    async def feed_mode(session: AsyncSession) -> str:
        return str(
            (
                await session.execute(select(UserModel.feed_mode).where(UserModel.id == user.id))
            ).scalar_one()
        )

    assert _stored_languages(user.id) == before
    assert run_db_operation(feed_mode) == "personalized"
