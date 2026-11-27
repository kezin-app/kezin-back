"""Pending re-consents, computed on read (users.md §2.2; BRQ-01 A22; BRQ-14 A3).

The one computation behind `pending_consents` of `/v1/users/me` and `/v1/users/me/consents`;
`ConsentStatusReader.has_pending_consents` applies the same rule (`pending_c1_document_types`)
to the same inputs, so `consent_required` agrees with it.
"""

from collections.abc import Sequence

from app.common.contracts.legal_documents import LegalDocumentVersion, LegalDocumentVersionReader
from app.modules.users.application.dto import PendingConsentDto
from app.modules.users.domain.entities import DocumentVersion
from app.modules.users.domain.enums import ConsentType
from app.modules.users.domain.rules.legal_document_versions import pending_c1_document_types
from app.modules.users.domain.rules.registration_documents import C1_DOCUMENT_TYPES


async def compute_pending_consents(
    legal_documents: LegalDocumentVersionReader,
    *,
    latest_c1_documents: Sequence[DocumentVersion] | None,
    language: str,
) -> tuple[PendingConsentDto, ...]:
    """The C1 documents to accept again, in the C1 order, with their current version and
    localized title. `latest_c1_documents` are those of the latest C1 record (`None` without
    one)."""
    baselines = await legal_documents.get_reconsent_baselines(C1_DOCUMENT_TYPES)
    pending_types = pending_c1_document_types(latest_c1_documents, baselines)
    if not pending_types:
        return ()
    current = await legal_documents.get_current_versions(pending_types, language)
    return tuple(_pending_consent(current[document_type]) for document_type in pending_types)


def _pending_consent(version: LegalDocumentVersion) -> PendingConsentDto:
    return PendingConsentDto(
        consent_type=ConsentType.C1,
        document=DocumentVersion(document_type=version.document_type, version=version.version),
        title=version.title,
        effective_at=version.effective_at,
        document_id=version.document_id,
    )
