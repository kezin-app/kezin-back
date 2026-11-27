"""`/v1/users/me/consents` and `/v1/users/me/acknowledgments` against the stack, and auth's
`consent_required` through the users `ConsentStatusReader` (users story 3-6 I/O matrix;
BRQ-02 S4.2, A6, A7, R6, AC7; BRQ-01 S6, A21, A22, R9, AC15; BRQ-14 S2.3, A3, AC6; BRQ-10 S2,
A8, R3)."""

from collections.abc import Collection, Generator, Mapping
from dataclasses import replace
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersion
from app.core.dependencies import get_legal_document_version_reader
from app.core.outbox.models import OutboxEventModel
from app.modules.users.domain.enums import UserStatus
from app.modules.users.infrastructure.integrations.static_legal_document_version_reader import (
    StaticLegalDocumentVersionReader,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAcknowledgmentModel,
    UserConsentRecordModel,
)
from app.modules.users.public.consent_status_reader import UsersConsentStatusReader
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation
from tests.sms_sign_in import SmsSignIn, discard_sms, restore_sms
from tests.users.integration.test_register_user_api_integration import _body, _register

pytestmark = pytest.mark.integration

C1_DOCUMENTS = [
    {"document_type": "terms_of_service", "version": "1.0"},
    {"document_type": "privacy_policy", "version": "1.0"},
    {"document_type": "personal_data_consent", "version": "1.0"},
]
C5_DOCUMENTS = [{"document_type": "consent_c5_marketing", "version": "1.0"}]
PARTICIPANT_DOCUMENTS = [
    {"document_type": "terms_of_service", "version": "1.0"},
    {"document_type": "community_rules", "version": "1.0"},
]
NEVER_RECORDED = {
    "granted": False,
    "reset_due_to_text_change": False,
    "documents": [],
    "changed_at": None,
    "method": None,
}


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

    async def is_current(self, document_type: LegalDocumentType, version: str) -> bool:
        if document_type == "privacy_policy":
            return version == "1.1"
        return await super().is_current(document_type, version)


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    integration_client.app.dependency_overrides.pop(get_legal_document_version_reader, None)
    restore_sms(integration_client.app)


class Registered:
    def __init__(self, client: TestClient, settings: Any) -> None:
        response = _register(client, _body(SmsSignIn(client, settings).registration_token()))
        assert response.status_code == 201, response.text
        body = response.json()
        self.client = client
        self.user_id = UUID(body["user_id"])
        self.access_token = str(body["tokens"]["access_token"])
        self.refresh_token = str(body["tokens"]["refresh_token"])

    def headers(self) -> dict[str, str]:
        return {**auth_headers(self.access_token), "Accept-Language": "en"}

    def consents(self) -> httpx.Response:
        return self.client.get("/v1/users/me/consents", headers=self.headers())

    def record(self, **body: Any) -> httpx.Response:
        return self.client.post("/v1/users/me/consents", headers=self.headers(), json=body)

    def acknowledge(
        self, acknowledgment_type: str, documents: list[dict[str, str]]
    ) -> httpx.Response:
        return self.client.post(
            "/v1/users/me/acknowledgments",
            headers=self.headers(),
            json={"type": acknowledgment_type, "accepted": True, "documents": documents},
        )

    def records(self) -> list[Any]:
        async def read(session: AsyncSession) -> list[Any]:
            rows = await session.execute(
                select(UserConsentRecordModel)
                .where(UserConsentRecordModel.user_id == self.user_id)
                .order_by(UserConsentRecordModel.recorded_at)
            )
            return list(rows.scalars())

        return run_db_operation(read)

    def consent_events(self) -> int:
        async def read(session: AsyncSession) -> int:
            return int(
                await session.scalar(
                    select(func.count())
                    .select_from(OutboxEventModel)
                    .where(
                        OutboxEventModel.name == "users.consent.changed",
                        OutboxEventModel.payload["user_id"].astext == str(self.user_id),
                    )
                )
                or 0
            )

        return run_db_operation(read)


@pytest.fixture()
def user(client: TestClient, integration_settings: Any) -> Registered:
    return Registered(client, integration_settings)


def test_a_registered_user_reads_c1_and_unrecorded_c2_c5(user: Registered) -> None:
    response = user.consents()

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserConsentsResponse")
    assert body["c1"]["granted"] is True
    assert body["c1"]["method"] == "registration"
    assert body["c1"]["documents"] == C1_DOCUMENTS
    assert body["c1"]["reset_due_to_text_change"] is False
    assert body["c2"] == NEVER_RECORDED
    assert body["c5"] == NEVER_RECORDED
    assert body["marketing_max_sends_per_7_days"] == 2
    assert body["pending_consents"] == []


def test_c5_on_then_off_by_the_push_link(user: Registered) -> None:
    events_before = user.consent_events()

    granted = user.record(
        consent_type="c5", granted=True, method="settings", documents=C5_DOCUMENTS
    )

    assert granted.status_code == 200, granted.text
    assert_matches_contract_schema(granted.json(), "UserConsentsResponse")
    assert granted.json()["c5"]["granted"] is True
    assert granted.json()["c5"]["documents"] == C5_DOCUMENTS
    assert user.consent_events() == events_before + 1

    async def marketing(session: AsyncSession) -> Mapping[UUID, bool]:
        reader = UsersConsentStatusReader(session, StaticLegalDocumentVersionReader())
        return await reader.get_marketing_consents([user.user_id])

    assert run_db_operation(marketing) == {user.user_id: True}

    withdrawn = user.record(consent_type="c5", granted=False, method="push_link", documents=[])

    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["c5"]["granted"] is False
    assert withdrawn.json()["c5"]["method"] == "push_link"
    assert run_db_operation(marketing) == {user.user_id: False}
    assert [(row.consent_type, row.granted, row.method) for row in user.records()] == [
        ("c1", True, "registration"),
        ("c5", True, "settings"),
        ("c5", False, "push_link"),
    ]
    assert user.consent_events() == events_before + 2


def test_a_change_that_leaves_the_consent_as_it_is_writes_nothing(user: Registered) -> None:
    off = user.record(consent_type="c5", granted=False, method="settings", documents=[])
    assert off.status_code == 200, off.text
    assert off.json()["c5"] == NEVER_RECORDED
    assert len(user.records()) == 1

    granted = user.record(
        consent_type="c5", granted=True, method="settings", documents=C5_DOCUMENTS
    )
    events = user.consent_events()
    again = user.record(consent_type="c5", granted=True, method="settings", documents=C5_DOCUMENTS)

    assert again.status_code == 200, again.text
    assert_matches_contract_schema(again.json(), "UserConsentsResponse")
    assert again.json() == granted.json()
    assert len(user.records()) == 2
    assert user.consent_events() == events

    user.record(consent_type="c5", granted=False, method="push_link", documents=[])
    repeated = user.record(consent_type="c5", granted=False, method="settings", documents=[])

    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["c5"]["method"] == "push_link"
    assert [(row.granted, row.method) for row in user.records()][1:] == [
        (True, "settings"),
        (False, "push_link"),
    ]
    assert user.consent_events() == events + 1


def test_c5_on_an_old_version_is_not_current(user: Registered) -> None:
    response = user.record(
        consent_type="c5",
        granted=True,
        method="settings",
        documents=[{"document_type": "consent_c5_marketing", "version": "0.9"}],
    )

    assert_error_response(response, status=409, error_code="DOCUMENT_VERSION_NOT_CURRENT")
    assert len(user.records()) == 1


def test_withdrawing_c1_requires_deletion(user: Registered) -> None:
    response = user.record(consent_type="c1", granted=False, method="settings", documents=[])

    assert_error_response(response, status=409, error_code="CONSENT_WITHDRAWAL_REQUIRES_DELETION")
    assert len(user.records()) == 1


def test_a_grant_without_documents_is_consent_required(user: Registered) -> None:
    response = user.record(consent_type="c2", granted=True, method="settings", documents=[])

    assert_error_response(response, status=422, error_code="CONSENT_REQUIRED")


def test_a_method_that_does_not_fit_is_validation_failed(user: Registered) -> None:
    response = user.record(
        consent_type="c5", granted=True, method="push_link", documents=C5_DOCUMENTS
    )

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_a_pending_reconsent_is_listed_required_by_auth_and_accepted(
    client: TestClient, user: Registered
) -> None:
    client.app.dependency_overrides[get_legal_document_version_reader] = PrivacyPolicyReconsent

    listed = user.consents()
    refreshed = client.post("/v1/auth/refresh", json={"refresh_token": user.refresh_token})
    me = client.get("/v1/users/me", headers=user.headers())

    assert listed.status_code == 200, listed.text
    assert [item["document"] for item in listed.json()["pending_consents"]] == [
        {"document_type": "privacy_policy", "version": "1.1"}
    ]
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["consent_required"] is True
    assert me.json()["pending_consents"] == listed.json()["pending_consents"]

    omitted = user.record(consent_type="c1", granted=True, method="re_consent", documents=[])
    assert_error_response(omitted, status=422, error_code="CONSENT_REQUIRED")
    assert len(user.records()) == 1

    accepted = user.record(
        consent_type="c1",
        granted=True,
        method="re_consent",
        documents=[{"document_type": "privacy_policy", "version": "1.1"}],
    )

    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    assert body["pending_consents"] == []
    assert body["c1"]["method"] == "re_consent"
    assert body["c1"]["documents"] == [
        {"document_type": "terms_of_service", "version": "1.0"},
        {"document_type": "privacy_policy", "version": "1.1"},
        {"document_type": "personal_data_consent", "version": "1.0"},
    ]
    again = client.post(
        "/v1/auth/refresh", json={"refresh_token": refreshed.json()["tokens"]["refresh_token"]}
    )
    assert again.json()["consent_required"] is False


def test_a_participant_acknowledgment_is_stored_once(user: Registered) -> None:
    first = user.acknowledge("participant", list(reversed(PARTICIPANT_DOCUMENTS)))
    second = user.acknowledge("participant", PARTICIPANT_DOCUMENTS)

    assert first.status_code == 201, first.text
    assert_matches_contract_schema(first.json(), "UserAcknowledgmentResponse")
    assert first.json()["type"] == "participant"
    assert first.json()["documents"] == PARTICIPANT_DOCUMENTS
    assert second.status_code == 201, second.text
    assert second.json() == first.json()

    async def count(session: AsyncSession) -> int:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(UserAcknowledgmentModel)
                .where(UserAcknowledgmentModel.user_id == user.user_id)
            )
            or 0
        )

    assert run_db_operation(count) == 1
    me = user.client.get("/v1/users/me", headers=user.headers()).json()
    assert me["risk_acknowledgments"]["participant"]["is_current"] is True
    assert me["risk_acknowledgments"]["organizer"]["is_current"] is False


def test_an_organizer_acknowledgment_without_the_organizer_terms_is_incomplete(
    user: Registered,
) -> None:
    response = user.acknowledge("organizer", PARTICIPANT_DOCUMENTS)

    assert_error_response(response, status=422, error_code="ACKNOWLEDGMENT_DOCUMENTS_INCOMPLETE")


def test_an_acknowledgment_on_an_old_version_is_not_current(user: Registered) -> None:
    response = user.acknowledge(
        "participant",
        [
            {"document_type": "terms_of_service", "version": "0.9"},
            {"document_type": "community_rules", "version": "1.0"},
        ],
    )

    assert_error_response(response, status=409, error_code="DOCUMENT_VERSION_NOT_CURRENT")


def test_an_unticked_acknowledgment_is_validation_failed(user: Registered) -> None:
    response = user.client.post(
        "/v1/users/me/acknowledgments",
        headers=user.headers(),
        json={"type": "participant", "accepted": False, "documents": PARTICIPANT_DOCUMENTS},
    )

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_a_restricted_session_cannot_change_consents(
    client: TestClient, integration_settings: Any
) -> None:
    banned = create_authenticated_user(client, integration_settings, status=UserStatus.BANNED)
    headers = auth_headers(banned.access_token)

    for response in (
        client.get("/v1/users/me/consents", headers=headers),
        client.post(
            "/v1/users/me/consents",
            headers=headers,
            json={"consent_type": "c5", "granted": False, "method": "settings", "documents": []},
        ),
        client.post(
            "/v1/users/me/acknowledgments",
            headers=headers,
            json={"type": "participant", "accepted": True, "documents": PARTICIPANT_DOCUMENTS},
        ),
    ):
        assert response.status_code == 403, response.text


def test_consents_require_a_signed_in_user(client: TestClient) -> None:
    response = client.get("/v1/users/me/consents")

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
