"""INTERIM (epic 3): stands in for legal_documents `LegalDocumentVersionReader` until the
legal_documents epic.

Every document type has the current version `1.0`, in effect since 2026-11-01 Asia/Almaty, with
no re-consent; the legal_documents epic seeds `1.0` as each type's first version.
"""

from collections.abc import Collection, Mapping
from datetime import datetime, timedelta, timezone
from typing import get_args
from uuid import NAMESPACE_URL, uuid5

from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersion

_CURRENT_VERSION = "1.0"
_EFFECTIVE_AT = datetime(2026, 11, 1, tzinfo=timezone(timedelta(hours=5)))
_DOCUMENT_TYPES: frozenset[str] = frozenset(get_args(LegalDocumentType))


class StaticLegalDocumentVersionReader:
    """INTERIM (epic 3): stands in for legal_documents `LegalDocumentVersionReader` until the
    legal_documents epic. Every type is at version `1.0` and none requires re-consent."""

    async def get_current_version(
        self, document_type: LegalDocumentType, language: str = "ru"
    ) -> LegalDocumentVersion:
        return _current_version(document_type)

    async def get_current_versions(
        self, document_types: Collection[LegalDocumentType], language: str
    ) -> Mapping[str, LegalDocumentVersion]:
        return {document_type: _current_version(document_type) for document_type in document_types}

    async def get_reconsent_baselines(
        self, document_types: Collection[LegalDocumentType]
    ) -> Mapping[str, str]:
        return {}

    async def is_current(self, document_type: LegalDocumentType, version: str) -> bool:
        return document_type in _DOCUMENT_TYPES and version == _CURRENT_VERSION


def _current_version(document_type: LegalDocumentType) -> LegalDocumentVersion:
    return LegalDocumentVersion(
        document_id=uuid5(NAMESPACE_URL, f"kezin:legal:{document_type}:{_CURRENT_VERSION}"),
        document_type=document_type,
        version=_CURRENT_VERSION,
        effective_at=_EFFECTIVE_AT,
        requires_reconsent=False,
        title=document_type,
    )
