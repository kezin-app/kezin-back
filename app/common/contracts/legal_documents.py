"""Legal document version port. Owner: legal_documents. Consumer: users.

Implemented by `app/modules/legal_documents/public/legal_document_version_reader.py`.

`legal_documents.document.took_effect` v1 (`_events.md`) is declared here so that users can
subscribe to it; the legal_documents job `legal_documents.activate_due_versions` emits it.
`legal_documents.document.published` v1 is emitted when staff announce a version; it is
informational (no subscriber): clients show the notice from `upcoming`.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal, Protocol
from uuid import UUID

from app.common.events.envelope import EventDefinition

DOCUMENT_TOOK_EFFECT: Final = "legal_documents.document.took_effect"
DOCUMENT_TOOK_EFFECT_VERSION: Final = 1
DOCUMENT_PUBLISHED: Final = "legal_documents.document.published"
DOCUMENT_PUBLISHED_VERSION: Final = 1
LEGAL_DOCUMENTS_EVENTS: Final = (
    EventDefinition(DOCUMENT_TOOK_EFFECT, DOCUMENT_TOOK_EFFECT_VERSION),
    EventDefinition(DOCUMENT_PUBLISHED, DOCUMENT_PUBLISHED_VERSION),
)

LegalDocumentType = Literal[
    "terms_of_service",
    "privacy_policy",
    "personal_data_consent",
    "consent_c2_location",
    "consent_c5_marketing",
    "community_rules",
    "organizer_terms",
    "moderation_policy",
]


@dataclass(frozen=True)
class LegalDocumentVersion:
    document_id: UUID  # text id in the requested language (falls back to ru)
    document_type: LegalDocumentType
    version: str
    effective_at: datetime
    requires_reconsent: bool
    title: str


class LegalDocumentVersionReader(Protocol):
    async def get_current_version(
        self, document_type: LegalDocumentType, language: str = "ru"
    ) -> LegalDocumentVersion: ...

    async def get_current_versions(
        self, document_types: Collection[LegalDocumentType], language: str
    ) -> Mapping[str, LegalDocumentVersion]: ...

    async def get_reconsent_baselines(
        self, document_types: Collection[LegalDocumentType]
    ) -> Mapping[str, str]: ...

    async def is_current(self, document_type: LegalDocumentType, version: str) -> bool: ...
