import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.common.contracts.eligibility import OrganizerEligibility
from app.common.contracts.identity import PhoneStatus
from app.modules.users.domain.entities import Acknowledgment, DocumentVersion
from app.modules.users.domain.enums import AcknowledgmentType
from app.modules.users.public.organizer_eligibility_reader import UsersOrganizerEligibilityReader
from tests.users.fakes import ConsentRepositoryFake, LegalDocumentsFake


class _Identities:
    async def get_phone_status(self, user_ids: list[object]) -> dict[object, PhoneStatus]:
        return {user_id: PhoneStatus(phone_verified=False, phone_e164=None) for user_id in user_ids}


def _reader(
    status: str | None,
    consents: ConsentRepositoryFake | None = None,
    legal_documents: LegalDocumentsFake | None = None,
) -> UsersOrganizerEligibilityReader:
    session = AsyncMock()
    session.scalar.return_value = status
    reader = UsersOrganizerEligibilityReader(
        session,
        _Identities(),  # type: ignore[arg-type]
        legal_documents or LegalDocumentsFake(),
    )
    reader._consents = consents or ConsentRepositoryFake()  # type: ignore[assignment]
    return reader


def test_an_organizer_acknowledgment_is_accepted_until_a_newer_baseline() -> None:
    user_id = uuid4()
    consents = ConsentRepositoryFake()
    consents.acknowledgments[(user_id, AcknowledgmentType.ORGANIZER, "key")] = Acknowledgment(
        type=AcknowledgmentType.ORGANIZER,
        documents=(
            DocumentVersion(document_type="terms_of_service", version="1.0"),
            DocumentVersion(document_type="community_rules", version="1.0"),
            DocumentVersion(document_type="organizer_terms", version="1.0"),
        ),
        accepted_at=datetime(2026, 11, 27, tzinfo=UTC),
    )

    current = asyncio.run(_reader("active", consents).get_eligibility(user_id))
    outdated = asyncio.run(
        _reader(
            "active", consents, LegalDocumentsFake(baselines={"terms_of_service": "1.1"})
        ).get_eligibility(user_id)
    )

    assert current.organizer_acknowledgment_accepted is True
    assert outdated.organizer_acknowledgment_accepted is False


def test_without_an_organizer_acknowledgment_it_is_not_accepted() -> None:
    assert asyncio.run(_reader("suspended").get_eligibility(uuid4())) == OrganizerEligibility(
        account_status="suspended",
        phone_verified=False,
        organizer_acknowledgment_accepted=False,
    )


def test_an_unknown_user_raises_lookup_error() -> None:
    with pytest.raises(LookupError):
        asyncio.run(_reader(None).get_eligibility(uuid4()))
