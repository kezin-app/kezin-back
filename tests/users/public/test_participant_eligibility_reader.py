import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.common.contracts.eligibility import ParticipantEligibility
from app.common.contracts.identity import PhoneStatus
from app.modules.users.domain.entities import Acknowledgment, DocumentVersion
from app.modules.users.domain.enums import AcknowledgmentType
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.public.participant_eligibility_reader import (
    UsersParticipantEligibilityReader,
)
from tests.users.fakes import ConsentRepositoryFake, LegalDocumentsFake


class _Identities:
    async def get_phone_status(self, user_ids: list[object]) -> dict[object, PhoneStatus]:
        return {user_id: PhoneStatus(phone_verified=True, phone_e164=None) for user_id in user_ids}


def _session(row: object) -> AsyncMock:
    result = MagicMock()
    result.one_or_none.return_value = row
    session = AsyncMock()
    session.execute.return_value = result
    return session


def _reader(
    row: object,
    consents: ConsentRepositoryFake,
    legal_documents: LegalDocumentsFake | None = None,
) -> UsersParticipantEligibilityReader:
    reader = UsersParticipantEligibilityReader(
        _session(row),
        _Identities(),  # type: ignore[arg-type]
        legal_documents or LegalDocumentsFake(),
    )
    reader._consents = consents  # type: ignore[assignment]
    return reader


def test_the_eligibility_carries_age_on_the_date_gender_and_the_acknowledgment() -> None:
    user_id = uuid4()
    consents = ConsentRepositoryFake()
    consents.acknowledgments[(user_id, AcknowledgmentType.PARTICIPANT, "key")] = Acknowledgment(
        type=AcknowledgmentType.PARTICIPANT,
        documents=(
            DocumentVersion(document_type="terms_of_service", version="1.0"),
            DocumentVersion(document_type="community_rules", version="1.0"),
        ),
        accepted_at=MagicMock(),
    )
    row = SimpleNamespace(status="active", date_of_birth=date(2000, 6, 15), gender="female")

    result = asyncio.run(_reader(row, consents).get_eligibility(user_id, date(2026, 6, 14)))

    assert result == ParticipantEligibility(
        account_status="active",
        phone_verified=True,
        participant_acknowledgment_accepted=True,
        age_years=25,
        gender="female",
    )

    outdated = asyncio.run(
        _reader(
            row, consents, LegalDocumentsFake(baselines={"terms_of_service": "1.1"})
        ).get_eligibility(user_id, date(2026, 6, 14))
    )
    assert outdated.participant_acknowledgment_accepted is False


def test_an_unknown_user_raises_lookup_error() -> None:
    with pytest.raises(LookupError):
        asyncio.run(
            _reader(None, ConsentRepositoryFake()).get_eligibility(uuid4(), date(2026, 1, 1))
        )


def test_a_row_without_a_date_of_birth_is_a_defect() -> None:
    row = SimpleNamespace(status="active", date_of_birth=None, gender=None)

    with pytest.raises(AppAccountMissingError):
        asyncio.run(
            _reader(row, ConsentRepositoryFake()).get_eligibility(uuid4(), date(2026, 1, 1))
        )
