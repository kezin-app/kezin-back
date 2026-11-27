"""The users `ConsentStatusReader` and eligibility readers over the stored rows (users story 3-6
I/O matrix "Eligibility"; `_ports.md`; BRQ-01 R6, S6, A22; BRQ-05 4.3; BRQ-10 S2, R3, AC7;
Decision Q-GENDER)."""

from collections.abc import Generator, Mapping, Sequence
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.eligibility import OrganizerEligibility, ParticipantEligibility
from app.core.security import get_identifier_hasher
from app.modules.auth.public.identity_reader import AuthIdentityReader
from app.modules.users.domain.enums import UserStatus
from app.modules.users.infrastructure.integrations.static_legal_document_version_reader import (
    StaticLegalDocumentVersionReader,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserConsentRecordModel
from app.modules.users.public.consent_status_reader import UsersConsentStatusReader
from app.modules.users.public.organizer_eligibility_reader import UsersOrganizerEligibilityReader
from app.modules.users.public.participant_eligibility_reader import (
    UsersParticipantEligibilityReader,
)
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation
from tests.sms_sign_in import SmsSignIn, discard_sms, restore_sms
from tests.users.integration.test_register_user_api_integration import ADULT, _body, _register

pytestmark = pytest.mark.integration

PARTICIPANT_DOCUMENTS = [
    {"document_type": "terms_of_service", "version": "1.0"},
    {"document_type": "community_rules", "version": "1.0"},
]
C5_DOCUMENTS = [{"document_type": "consent_c5_marketing", "version": "1.0"}]


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _registered(client: TestClient, token: str, *, c5: bool = False) -> tuple[UUID, str]:
    body = _body(token)
    if c5:
        body["consents"] = {
            **body["consents"],
            "c5_granted": True,
            "documents": [*body["consents"]["documents"], *C5_DOCUMENTS],
        }
    response = _register(client, body)
    assert response.status_code == 201, response.text
    return UUID(response.json()["user_id"]), str(response.json()["tokens"]["access_token"])


def _participant(user_id: UUID, on: date) -> ParticipantEligibility:
    async def read(session: AsyncSession) -> ParticipantEligibility:
        reader = UsersParticipantEligibilityReader(
            session,
            AuthIdentityReader(session, get_identifier_hasher()),
            StaticLegalDocumentVersionReader(),
        )
        return await reader.get_eligibility(user_id, on)

    return run_db_operation(read)


def _organizer(user_id: UUID) -> OrganizerEligibility:
    async def read(session: AsyncSession) -> OrganizerEligibility:
        reader = UsersOrganizerEligibilityReader(
            session,
            AuthIdentityReader(session, get_identifier_hasher()),
            StaticLegalDocumentVersionReader(),
        )
        return await reader.get_eligibility(user_id)

    return run_db_operation(read)


def test_an_adult_with_a_phone_and_a_participant_acknowledgment_is_eligible(
    client: TestClient, integration_settings: Any
) -> None:
    user_id, access_token = _registered(
        client, SmsSignIn(client, integration_settings).registration_token()
    )
    patched = client.patch(
        "/v1/users/me/profile", headers=auth_headers(access_token), json={"gender": "male"}
    )
    assert patched.status_code == 200, patched.text
    accepted = client.post(
        "/v1/users/me/acknowledgments",
        headers=auth_headers(access_token),
        json={"type": "participant", "accepted": True, "documents": PARTICIPANT_DOCUMENTS},
    )
    assert accepted.status_code == 201, accepted.text

    birthday = date(2026, ADULT.month, ADULT.day)
    day_before_birthday = birthday - timedelta(days=1)
    assert _participant(user_id, day_before_birthday) == ParticipantEligibility(
        account_status="active",
        phone_verified=True,
        participant_acknowledgment_accepted=True,
        age_years=2026 - ADULT.year - 1,
        gender="male",
    )
    assert _participant(user_id, birthday).age_years == 2026 - ADULT.year
    assert _organizer(user_id) == OrganizerEligibility(
        account_status="active", phone_verified=True, organizer_acknowledgment_accepted=False
    )

    organizer = client.post(
        "/v1/users/me/acknowledgments",
        headers=auth_headers(access_token),
        json={
            "type": "organizer",
            "accepted": True,
            "documents": [
                *PARTICIPANT_DOCUMENTS,
                {"document_type": "organizer_terms", "version": "1.0"},
            ],
        },
    )
    assert organizer.status_code == 201, organizer.text
    assert _organizer(user_id) == OrganizerEligibility(
        account_status="active", phone_verified=True, organizer_acknowledgment_accepted=True
    )


def test_an_unknown_user_raises_lookup_error() -> None:
    with pytest.raises(LookupError):
        _participant(uuid4(), date(2026, 1, 1))
    with pytest.raises(LookupError):
        _organizer(uuid4())


def test_marketing_reads_follow_the_latest_c5_of_active_accounts(
    client: TestClient, integration_settings: Any
) -> None:
    consenting, _ = _registered(
        client, SmsSignIn(client, integration_settings).registration_token(), c5=True
    )
    silent, _ = _registered(client, SmsSignIn(client, integration_settings).registration_token())
    banned = create_authenticated_user(client, integration_settings, status=UserStatus.BANNED)

    async def seed_banned_c5(session: AsyncSession) -> None:
        session.add(
            UserConsentRecordModel(
                user_id=banned.id,
                consent_type="c5",
                granted=True,
                documents=C5_DOCUMENTS,
                method="settings",
            )
        )
        await session.commit()

    run_db_operation(seed_banned_c5)

    async def read(session: AsyncSession) -> tuple[Mapping[UUID, bool], Sequence[UUID]]:
        reader = UsersConsentStatusReader(session, StaticLegalDocumentVersionReader())
        consents = await reader.get_marketing_consents([consenting, silent, banned.id])
        audience = await reader.list_marketing_consenting_user_ids(0, 100_000)
        return consents, audience

    consents, audience = run_db_operation(read)

    assert consents == {consenting: True, silent: False, banned.id: True}
    assert consenting in audience
    assert silent not in audience
    assert banned.id not in audience
    assert list(audience) == sorted(audience)
