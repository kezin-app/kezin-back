import asyncio

from app.modules.users.application.operations.compute_pending_consents_operation import (
    compute_pending_consents,
)
from app.modules.users.domain.entities import DocumentVersion
from app.modules.users.domain.enums import ConsentType
from tests.users.fakes import LegalDocumentsFake

ACCEPTED = (
    DocumentVersion(document_type="terms_of_service", version="1.0"),
    DocumentVersion(document_type="privacy_policy", version="1.0"),
    DocumentVersion(document_type="personal_data_consent", version="1.0"),
)


def test_nothing_is_pending_without_baselines() -> None:
    result = asyncio.run(
        compute_pending_consents(LegalDocumentsFake(), latest_c1_documents=ACCEPTED, language="ru")
    )

    assert result == ()


def test_a_newer_baseline_is_pending_with_the_current_version_and_title() -> None:
    legal_documents = LegalDocumentsFake(
        current={"terms_of_service": "1.2", "consent_c5_marketing": "2.0"},
        baselines={"terms_of_service": "1.1", "consent_c5_marketing": "2.0"},
    )

    result = asyncio.run(
        compute_pending_consents(legal_documents, latest_c1_documents=ACCEPTED, language="en")
    )

    assert [(item.consent_type, item.document, item.title) for item in result] == [
        (
            ConsentType.C1,
            DocumentVersion(document_type="terms_of_service", version="1.2"),
            "terms_of_service (en)",
        )
    ]
