"""Legal document versions and pending re-consent (users.md §2.2; BRQ-01 A22, BRQ-14 A3).

A version is `major.minor`, compared numerically (`1.10` is newer than `1.9`). A C1 document
type is pending when legal_documents has a re-consent baseline for it that is newer than the
version in the user's latest C1 record, or when that record does not list the type.
"""

from collections.abc import Mapping, Sequence

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import DocumentVersion
from app.modules.users.domain.rules.registration_documents import C1_DOCUMENT_TYPES


def parse_version(version: str) -> tuple[int, int]:
    """`"1.10"` → `(1, 10)`; the contract pattern is `^\\d+\\.\\d+$`."""
    major, minor = version.split(".")
    return int(major), int(minor)


def is_older_version(version: str, than: str) -> bool:
    return parse_version(version) < parse_version(than)


def pending_c1_document_types(
    c1_documents: Sequence[DocumentVersion] | None,
    baselines: Mapping[str, str],
) -> tuple[LegalDocumentType, ...]:
    """The C1 document types the user must accept again, in the C1 order.

    `c1_documents` are the documents of the latest C1 record (`None` without a record);
    `baselines` maps a type to its latest effective version with `requires_reconsent`.
    """
    accepted = {document.document_type: document.version for document in c1_documents or ()}
    return tuple(
        document_type
        for document_type in C1_DOCUMENT_TYPES
        if document_type in baselines
        and (
            document_type not in accepted
            or is_older_version(accepted[document_type], baselines[document_type])
        )
    )
