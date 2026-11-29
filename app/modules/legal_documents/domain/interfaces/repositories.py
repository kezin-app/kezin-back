from collections.abc import Collection, Mapping
from typing import Protocol

from app.modules.legal_documents.domain.entities import CurrentVersionRecord


class LegalDocumentRepository(Protocol):
    async def list_current(
        self, document_types: Collection[str], language: str
    ) -> Mapping[str, CurrentVersionRecord]:
        """The `effective` version of each type with its text in `language`, else in `ru`.
        A type without an effective version, or without any such text, is absent."""
        ...

    async def list_reconsent_versions(
        self, document_types: Collection[str]
    ) -> Mapping[str, list[str]]:
        """Per type, the versions that are `effective` or `superseded` and require re-consent."""
        ...

    async def get_effective_version(self, document_type: str) -> str | None: ...
