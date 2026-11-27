"""The documents a registration consent carries (BRQ-01 S5.2, R9; BRQ-14 S2.3, AC6).

C1 is given with the Terms, the Privacy Policy and the personal-data consent; C5, when ticked,
with the marketing consent. The request lists the exact version of each document shown. A type
outside the required set, a duplicate type, or the marketing consent sent with C5 unticked is a
malformed request; a missing required type means the consent was not given.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import DocumentVersion

C1_DOCUMENT_TYPES: Final[tuple[LegalDocumentType, ...]] = (
    "terms_of_service",
    "privacy_policy",
    "personal_data_consent",
)
C5_DOCUMENT_TYPES: Final[tuple[LegalDocumentType, ...]] = ("consent_c5_marketing",)


class DocumentSetProblem(StrEnum):
    MALFORMED = "malformed"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class RegistrationDocuments:
    """The documents of the C1 record and, when C5 is ticked, of the C5 record."""

    c1: tuple[DocumentVersion, ...]
    c5: tuple[DocumentVersion, ...] | None

    @property
    def all(self) -> tuple[DocumentVersion, ...]:
        return self.c1 + (self.c5 or ())


def required_document_types(*, c5_granted: bool) -> tuple[LegalDocumentType, ...]:
    return C1_DOCUMENT_TYPES + (C5_DOCUMENT_TYPES if c5_granted else ())


def document_set_problem(
    documents: Sequence[DocumentVersion], *, c5_granted: bool
) -> DocumentSetProblem | None:
    """Why the listed documents cannot be the consent's documents, or `None`."""
    types = [document.document_type for document in documents]
    required = required_document_types(c5_granted=c5_granted)
    if len(set(types)) != len(types) or not set(types) <= set(required):
        return DocumentSetProblem.MALFORMED
    if set(types) != set(required):
        return DocumentSetProblem.MISSING
    return None


def split_registration_documents(
    documents: Sequence[DocumentVersion], *, c5_granted: bool
) -> RegistrationDocuments:
    """The C1 and C5 documents in the required order; the set must have no problem."""
    by_type = {document.document_type: document for document in documents}
    return RegistrationDocuments(
        c1=tuple(by_type[document_type] for document_type in C1_DOCUMENT_TYPES),
        c5=(
            tuple(by_type[document_type] for document_type in C5_DOCUMENT_TYPES)
            if c5_granted
            else None
        ),
    )
