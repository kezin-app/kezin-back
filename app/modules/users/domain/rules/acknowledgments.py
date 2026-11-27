"""Risk acknowledgments (users.md §2.3; BRQ-01 S6.1–S6.2, A21, A22, AC15).

The participant acknowledgment links the Terms and the Community Rules; the organizer one adds
the Organizer Terms. An acknowledgment is current when the latest row of its type lists every
required document with a version that is not older than the document's re-consent baseline; a
document without a baseline is current in any accepted version.

A new acknowledgment lists exactly the required documents. One row is kept per document set,
keyed by the sorted `type:version` list.
"""

from collections.abc import Mapping, Sequence
from typing import Final

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import DocumentVersion
from app.modules.users.domain.enums import AcknowledgmentType
from app.modules.users.domain.rules.legal_document_versions import is_older_version
from app.modules.users.domain.rules.registration_documents import DocumentSetProblem

PARTICIPANT_DOCUMENT_TYPES: Final[tuple[LegalDocumentType, ...]] = (
    "terms_of_service",
    "community_rules",
)
ORGANIZER_DOCUMENT_TYPES: Final[tuple[LegalDocumentType, ...]] = (
    *PARTICIPANT_DOCUMENT_TYPES,
    "organizer_terms",
)
ACKNOWLEDGMENT_DOCUMENT_TYPES: Final[Mapping[AcknowledgmentType, tuple[LegalDocumentType, ...]]] = {
    AcknowledgmentType.PARTICIPANT: PARTICIPANT_DOCUMENT_TYPES,
    AcknowledgmentType.ORGANIZER: ORGANIZER_DOCUMENT_TYPES,
}


def required_document_types(
    acknowledgment_type: AcknowledgmentType,
) -> tuple[LegalDocumentType, ...]:
    return ACKNOWLEDGMENT_DOCUMENT_TYPES[acknowledgment_type]


def is_acknowledgment_current(
    acknowledgment_type: AcknowledgmentType,
    accepted_documents: Sequence[DocumentVersion] | None,
    baselines: Mapping[str, str],
) -> bool:
    """`accepted_documents` are those of the latest row of the type (`None` without a row)."""
    if accepted_documents is None:
        return False
    accepted = {document.document_type: document.version for document in accepted_documents}
    for document_type in required_document_types(acknowledgment_type):
        version = accepted.get(document_type)
        if version is None:
            return False
        baseline = baselines.get(document_type)
        if baseline is not None and is_older_version(version, baseline):
            return False
    return True


def acknowledgment_document_problem(
    acknowledgment_type: AcknowledgmentType, documents: Sequence[DocumentVersion]
) -> DocumentSetProblem | None:
    """Why `documents` cannot be the acknowledgment's documents, or `None`: an extra or
    duplicate type is malformed; a missing required type makes the set incomplete."""
    types = [document.document_type for document in documents]
    required = set(required_document_types(acknowledgment_type))
    if len(set(types)) != len(types) or not set(types) <= required:
        return DocumentSetProblem.MALFORMED
    if set(types) != required:
        return DocumentSetProblem.MISSING
    return None


def ordered_acknowledgment_documents(
    acknowledgment_type: AcknowledgmentType, documents: Sequence[DocumentVersion]
) -> tuple[DocumentVersion, ...]:
    """The documents in the required order; the set must have no problem."""
    by_type = {document.document_type: document for document in documents}
    return tuple(
        by_type[document_type] for document_type in required_document_types(acknowledgment_type)
    )


def documents_key(documents: Sequence[DocumentVersion]) -> str:
    """The canonical `type:version,…` key of a document set, sorted (users.md §2.3)."""
    return ",".join(
        sorted(f"{document.document_type}:{document.version}" for document in documents)
    )
