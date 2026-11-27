"""Consent changes after registration (users.md §2.2; BRQ-02 S4.2, A6, A7, R6; BRQ-01 A22;
BRQ-10 S2, A8, R3).

- **Methods.** `settings` grants or withdraws C2 and C5; `push_link` only withdraws C5;
  `re_consent` only grants C1. C1 is never withdrawn here: that is account deletion.
- **Documents.** A grant lists the versions shown: C2 exactly the C2 text, C5 exactly the C5 text,
  a C1 re-consent every pending C1 document and only C1 documents. A withdrawal stores none. The
  C1 re-consent record keeps the previous C1 documents with the sent versions in their place, so it
  stays a full C1 set; a merge that lacks a C1 document is refused.
- **No-op.** A change whose result equals the current state of the type writes nothing.
- **C5 reset (BRQ-10 A8).** A new C5 text that requires re-consent closes every granted C5 whose
  C5 text version is older; the user sees the reason once, while the latest C5 row is the
  `text_changed` one and its notice is unseen.
"""

from collections.abc import Collection, Mapping, Sequence
from typing import Final

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from app.modules.users.domain.rules.legal_document_versions import is_older_version
from app.modules.users.domain.rules.registration_documents import (
    C1_DOCUMENT_TYPES,
    C5_DOCUMENT_TYPES,
    DocumentSetProblem,
)

C2_DOCUMENT_TYPES: Final[tuple[LegalDocumentType, ...]] = ("consent_c2_location",)
C5_DOCUMENT_TYPE: Final[LegalDocumentType] = "consent_c5_marketing"
MARKETING_MAX_SENDS_PER_7_DAYS: Final = 2
RESET_BATCH_SIZE: Final = 500

_ALLOWED_CHANGES: Final[frozenset[tuple[ConsentType, bool, ConsentMethod]]] = frozenset(
    {
        (ConsentType.C2, True, ConsentMethod.SETTINGS),
        (ConsentType.C2, False, ConsentMethod.SETTINGS),
        (ConsentType.C5, True, ConsentMethod.SETTINGS),
        (ConsentType.C5, False, ConsentMethod.SETTINGS),
        (ConsentType.C5, False, ConsentMethod.PUSH_LINK),
        (ConsentType.C1, True, ConsentMethod.RE_CONSENT),
    }
)
_GRANT_DOCUMENT_TYPES: Final[Mapping[ConsentType, tuple[LegalDocumentType, ...]]] = {
    ConsentType.C1: C1_DOCUMENT_TYPES,
    ConsentType.C2: C2_DOCUMENT_TYPES,
    ConsentType.C5: C5_DOCUMENT_TYPES,
}


def is_c1_withdrawal(consent_type: ConsentType, granted: bool) -> bool:
    return consent_type is ConsentType.C1 and not granted


def is_allowed_change(consent_type: ConsentType, granted: bool, method: ConsentMethod) -> bool:
    """Whether the method fits the consent type and direction."""
    return (consent_type, granted, method) in _ALLOWED_CHANGES


def grant_document_problem(
    consent_type: ConsentType,
    documents: Sequence[DocumentVersion],
    pending_c1_types: Collection[LegalDocumentType],
) -> DocumentSetProblem | None:
    """Why `documents` cannot be the documents of a grant, or `None`.

    A type outside the consent's set or a duplicate type is malformed; a missing required type
    (for C1 a pending type) means the consent was not given. `pending_c1_types` is used for C1.
    """
    types = [document.document_type for document in documents]
    allowed = _GRANT_DOCUMENT_TYPES[consent_type]
    if len(set(types)) != len(types) or not set(types) <= set(allowed):
        return DocumentSetProblem.MALFORMED
    required = set(pending_c1_types) if consent_type is ConsentType.C1 else set(allowed)
    if not types or not required <= set(types):
        return DocumentSetProblem.MISSING
    return None


def merge_reconsent_documents(
    previous: Sequence[DocumentVersion] | None, accepted: Sequence[DocumentVersion]
) -> tuple[DocumentVersion, ...]:
    """The documents of a C1 re-consent record, in the C1 order: the previous C1 documents with
    the accepted versions in their place."""
    by_type = {document.document_type: document for document in previous or ()}
    by_type.update({document.document_type: document for document in accepted})
    return tuple(
        by_type[document_type] for document_type in C1_DOCUMENT_TYPES if document_type in by_type
    )


def is_full_c1_set(documents: Sequence[DocumentVersion]) -> bool:
    """Whether the documents list every C1 document type; a C1 record never holds less."""
    return {document.document_type for document in documents} >= set(C1_DOCUMENT_TYPES)


def is_unchanged_state(
    latest: ConsentRecord | None, granted: bool, documents: Sequence[DocumentVersion]
) -> bool:
    """Whether a change would leave the consent as it is: the same `granted` and, for a grant,
    the same documents. A never-recorded type counts as not granted."""
    if latest is None or not latest.granted:
        return not granted
    return granted and tuple(latest.documents) == tuple(documents)


def is_reset_notice_due(latest_c5: ConsentRecord | None) -> bool:
    """True while the latest C5 row is a `text_changed` reset the user has not seen."""
    return (
        latest_c5 is not None
        and latest_c5.method is ConsentMethod.TEXT_CHANGED
        and latest_c5.reset_notice_seen_at is None
    )


def needs_text_change_reset(latest_c5: ConsentRecord, new_version: str) -> bool:
    """Whether a new C5 text version closes this latest C5 row: it is granted on an older C5
    text. A grant already on the new version (or a later one) stays, so a redelivery is a no-op.
    """
    if not latest_c5.granted:
        return False
    accepted = next(
        (
            document.version
            for document in latest_c5.documents
            if document.document_type == C5_DOCUMENT_TYPE
        ),
        None,
    )
    return accepted is None or is_older_version(accepted, new_version)
