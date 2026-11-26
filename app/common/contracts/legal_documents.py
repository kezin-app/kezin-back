"""Legal document version port. Owner: legal_documents. Consumer: users.

Until the legal_documents epic, users binds it to an interim adapter (every first version is
`1.0`).
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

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
