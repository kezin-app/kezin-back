from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import DocumentVersion
from app.modules.users.domain.rules.registration_documents import (
    DocumentSetProblem,
    document_set_problem,
    split_registration_documents,
)


def _documents(*types: LegalDocumentType) -> list[DocumentVersion]:
    return [DocumentVersion(document_type=document_type, version="1.0") for document_type in types]


C1 = ("privacy_policy", "terms_of_service", "personal_data_consent")


def test_the_three_c1_documents_are_the_c1_consent() -> None:
    documents = _documents(*C1)

    assert document_set_problem(documents, c5_granted=False) is None
    split = split_registration_documents(documents, c5_granted=False)
    assert [document.document_type for document in split.c1] == [
        "terms_of_service",
        "privacy_policy",
        "personal_data_consent",
    ]
    assert split.c5 is None


def test_c5_ticked_takes_the_marketing_consent_as_its_own_record() -> None:
    documents = _documents(*C1, "consent_c5_marketing")

    assert document_set_problem(documents, c5_granted=True) is None
    split = split_registration_documents(documents, c5_granted=True)
    assert split.c5 == (DocumentVersion(document_type="consent_c5_marketing", version="1.0"),)
    assert len(split.all) == 4


def test_a_missing_c1_document_is_missing() -> None:
    documents = _documents("terms_of_service", "privacy_policy")

    assert document_set_problem(documents, c5_granted=False) is DocumentSetProblem.MISSING


def test_c5_ticked_without_its_document_is_missing() -> None:
    assert document_set_problem(_documents(*C1), c5_granted=True) is DocumentSetProblem.MISSING


def test_the_marketing_document_with_c5_unticked_is_malformed() -> None:
    documents = _documents(*C1, "consent_c5_marketing")

    assert document_set_problem(documents, c5_granted=False) is DocumentSetProblem.MALFORMED


def test_a_document_outside_the_consent_is_malformed() -> None:
    documents = _documents(*C1, "community_rules")

    assert document_set_problem(documents, c5_granted=False) is DocumentSetProblem.MALFORMED


def test_a_duplicate_type_is_malformed_even_with_another_missing() -> None:
    documents = _documents("terms_of_service", "terms_of_service", "privacy_policy")

    assert document_set_problem(documents, c5_granted=False) is DocumentSetProblem.MALFORMED
