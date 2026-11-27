import asyncio
import inspect
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.common.contracts.consents import ConsentStatusReader
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from app.modules.users.public.consent_status_reader import UsersConsentStatusReader
from tests.users.fakes import ConsentRepositoryFake, LegalDocumentsFake

AT = datetime(2026, 11, 20, tzinfo=UTC)


def _record(
    user_id: UUID, consent_type: ConsentType, granted: bool, *documents: str
) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=user_id,
        consent_type=consent_type,
        granted=granted,
        documents=tuple(
            DocumentVersion(document_type=document, version="1.0")  # type: ignore[arg-type]
            for document in documents
        ),
        method=ConsentMethod.REGISTRATION,
        recorded_at=AT,
    )


def _reader(
    consents: ConsentRepositoryFake, legal_documents: LegalDocumentsFake | None = None
) -> UsersConsentStatusReader:
    reader = UsersConsentStatusReader(AsyncMock(), legal_documents or LegalDocumentsFake())
    reader._consents = consents  # type: ignore[assignment]
    return reader


def test_the_reader_implements_every_port_method() -> None:
    for name, member in vars(ConsentStatusReader).items():
        if inspect.iscoroutinefunction(member):
            implementation = getattr(UsersConsentStatusReader, name)
            assert list(inspect.signature(implementation).parameters) == list(
                inspect.signature(member).parameters
            )


def test_pending_consents_follow_the_reconsent_baselines() -> None:
    user_id = uuid4()
    consents = ConsentRepositoryFake(
        _record(
            user_id,
            ConsentType.C1,
            True,
            "terms_of_service",
            "privacy_policy",
            "personal_data_consent",
        )
    )

    assert asyncio.run(_reader(consents).has_pending_consents(user_id)) is False
    assert (
        asyncio.run(
            _reader(
                consents, LegalDocumentsFake(baselines={"privacy_policy": "1.1"})
            ).has_pending_consents(user_id)
        )
        is True
    )


def test_marketing_reads_use_the_latest_c5() -> None:
    granted, withdrawn = uuid4(), uuid4()
    consents = ConsentRepositoryFake(
        _record(granted, ConsentType.C5, True, "consent_c5_marketing"),
        _record(withdrawn, ConsentType.C5, False),
        active_user_ids={granted, withdrawn},
    )
    unknown = uuid4()

    assert asyncio.run(_reader(consents).get_marketing_consents([granted, withdrawn, unknown])) == {
        granted: True,
        withdrawn: False,
        unknown: False,
    }
    assert asyncio.run(_reader(consents).list_marketing_consenting_user_ids(0, 10)) == [granted]


@pytest.mark.parametrize(("offset", "limit"), [(-1, 10), (0, 0)])
def test_an_invalid_page_raises(offset: int, limit: int) -> None:
    with pytest.raises(ValueError):
        asyncio.run(
            _reader(ConsentRepositoryFake()).list_marketing_consenting_user_ids(offset, limit)
        )
