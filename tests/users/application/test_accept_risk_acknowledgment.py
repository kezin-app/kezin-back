import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.common.contracts.legal_documents import LegalDocumentType
from app.common.exceptions.base import ApplicationError
from app.modules.users.application.dto import AcceptAcknowledgmentCommand
from app.modules.users.application.use_cases.accept_risk_acknowledgment import (
    AcceptRiskAcknowledgmentUseCase,
)
from app.modules.users.domain.entities import Acknowledgment, DocumentVersion
from app.modules.users.domain.enums import AcknowledgmentType
from tests.users.fakes import ConsentRepositoryFake, LegalDocumentsFake, UnitOfWorkSpy

NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)
PARTICIPANT_DOCUMENTS: tuple[tuple[LegalDocumentType, str], ...] = (
    ("community_rules", "1.0"),
    ("terms_of_service", "1.0"),
)


def _documents(*pairs: tuple[LegalDocumentType, str]) -> tuple[DocumentVersion, ...]:
    return tuple(DocumentVersion(document_type=type_, version=version) for type_, version in pairs)


def _accept(
    consents: ConsentRepositoryFake,
    user_id: UUID,
    acknowledgment_type: AcknowledgmentType,
    *documents: tuple[LegalDocumentType, str],
    unit_of_work: UnitOfWorkSpy | None = None,
) -> Acknowledgment:
    use_case = AcceptRiskAcknowledgmentUseCase(
        consents, LegalDocumentsFake(), unit_of_work or UnitOfWorkSpy(), clock=lambda: NOW
    )
    return asyncio.run(
        use_case.execute(
            user_id,
            AcceptAcknowledgmentCommand(type=acknowledgment_type, documents=_documents(*documents)),
        )
    )


def test_a_participant_acknowledgment_is_stored_in_the_required_order() -> None:
    consents = ConsentRepositoryFake()
    unit_of_work = UnitOfWorkSpy()
    user_id = uuid4()

    stored = _accept(
        consents,
        user_id,
        AcknowledgmentType.PARTICIPANT,
        *PARTICIPANT_DOCUMENTS,
        unit_of_work=unit_of_work,
    )

    assert stored == Acknowledgment(
        type=AcknowledgmentType.PARTICIPANT,
        documents=_documents(("terms_of_service", "1.0"), ("community_rules", "1.0")),
        accepted_at=NOW,
    )
    assert list(consents.acknowledgments) == [
        (user_id, AcknowledgmentType.PARTICIPANT, "community_rules:1.0,terms_of_service:1.0")
    ]
    assert unit_of_work.commits == 1


def test_the_same_set_again_returns_the_stored_row() -> None:
    consents = ConsentRepositoryFake()
    user_id = uuid4()

    first = _accept(consents, user_id, AcknowledgmentType.PARTICIPANT, *PARTICIPANT_DOCUMENTS)
    second = _accept(consents, user_id, AcknowledgmentType.PARTICIPANT, *PARTICIPANT_DOCUMENTS)

    assert first == second
    assert consents.acknowledgment_inserts == 1


@pytest.mark.parametrize(
    ("acknowledgment_type", "documents", "code"),
    [
        (
            AcknowledgmentType.ORGANIZER,
            PARTICIPANT_DOCUMENTS,
            "ACKNOWLEDGMENT_DOCUMENTS_INCOMPLETE",
        ),
        (
            AcknowledgmentType.PARTICIPANT,
            (("terms_of_service", "1.0"),),
            "ACKNOWLEDGMENT_DOCUMENTS_INCOMPLETE",
        ),
        (
            AcknowledgmentType.PARTICIPANT,
            (*PARTICIPANT_DOCUMENTS, ("organizer_terms", "1.0")),
            "VALIDATION_FAILED",
        ),
        (
            AcknowledgmentType.PARTICIPANT,
            (*PARTICIPANT_DOCUMENTS, ("community_rules", "1.0")),
            "VALIDATION_FAILED",
        ),
        (
            AcknowledgmentType.PARTICIPANT,
            (("community_rules", "1.0"), ("terms_of_service", "0.9")),
            "DOCUMENT_VERSION_NOT_CURRENT",
        ),
    ],
)
def test_a_refused_set_stores_nothing(
    acknowledgment_type: AcknowledgmentType,
    documents: tuple[tuple[LegalDocumentType, str], ...],
    code: str,
) -> None:
    consents = ConsentRepositoryFake()

    with pytest.raises(ApplicationError) as raised:
        _accept(consents, uuid4(), acknowledgment_type, *documents)

    assert raised.value.code == code
    assert consents.acknowledgments == {}
