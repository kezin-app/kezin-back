import pytest

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import DocumentVersion
from app.modules.users.domain.enums import AcknowledgmentType
from app.modules.users.domain.rules.acknowledgments import (
    acknowledgment_document_problem,
    documents_key,
    is_acknowledgment_current,
    ordered_acknowledgment_documents,
    required_document_types,
)
from app.modules.users.domain.rules.registration_documents import DocumentSetProblem

PARTICIPANT = AcknowledgmentType.PARTICIPANT
ORGANIZER = AcknowledgmentType.ORGANIZER


def _documents(*pairs: tuple[LegalDocumentType, str]) -> tuple[DocumentVersion, ...]:
    return tuple(DocumentVersion(document_type=type_, version=version) for type_, version in pairs)


def test_required_documents_per_type() -> None:
    assert required_document_types(PARTICIPANT) == ("terms_of_service", "community_rules")
    assert required_document_types(ORGANIZER) == (
        "terms_of_service",
        "community_rules",
        "organizer_terms",
    )


@pytest.mark.parametrize("acknowledgment_type", list(AcknowledgmentType))
def test_no_row_is_not_current(acknowledgment_type: AcknowledgmentType) -> None:
    assert not is_acknowledgment_current(acknowledgment_type, None, {})


def test_any_version_is_current_without_a_baseline() -> None:
    documents = _documents(("terms_of_service", "0.1"), ("community_rules", "1.0"))

    assert is_acknowledgment_current(PARTICIPANT, documents, {})


def test_a_missing_required_document_is_not_current() -> None:
    participant_set = _documents(("terms_of_service", "1.0"), ("community_rules", "1.0"))

    assert not is_acknowledgment_current(ORGANIZER, participant_set, {})
    assert not is_acknowledgment_current(PARTICIPANT, participant_set[:1], {})


@pytest.mark.parametrize(
    ("baselines", "is_current"),
    [
        ({"community_rules": "1.0"}, True),
        ({"community_rules": "1.2"}, False),
        ({"terms_of_service": "1.10"}, False),
        ({"organizer_terms": "5.0"}, True),
    ],
)
def test_a_version_older_than_its_baseline_is_not_current(
    baselines: dict[str, str], is_current: bool
) -> None:
    documents = _documents(("terms_of_service", "1.9"), ("community_rules", "1.0"))

    assert is_acknowledgment_current(PARTICIPANT, documents, baselines) is is_current


def test_a_new_acknowledgment_lists_exactly_the_required_documents() -> None:
    participant = _documents(("terms_of_service", "1.0"), ("community_rules", "1.0"))

    assert acknowledgment_document_problem(PARTICIPANT, participant) is None
    assert acknowledgment_document_problem(ORGANIZER, participant) is DocumentSetProblem.MISSING
    assert (
        acknowledgment_document_problem(
            PARTICIPANT, (*participant, *_documents(("organizer_terms", "1.0")))
        )
        is DocumentSetProblem.MALFORMED
    )
    assert (
        acknowledgment_document_problem(
            PARTICIPANT, (*participant, *_documents(("community_rules", "1.0")))
        )
        is DocumentSetProblem.MALFORMED
    )


def test_the_documents_key_is_the_sorted_type_version_list() -> None:
    sent = _documents(("community_rules", "1.0"), ("terms_of_service", "1.1"))

    assert documents_key(sent) == "community_rules:1.0,terms_of_service:1.1"
    assert ordered_acknowledgment_documents(PARTICIPANT, sent) == _documents(
        ("terms_of_service", "1.1"), ("community_rules", "1.0")
    )
