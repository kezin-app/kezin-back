from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.legal_documents.domain.entities import (
    CurrentVersionRecord,
    DocumentDetailRecord,
    DocumentSummaryRecord,
    VersionRow,
)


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


class LegalDocumentQueryRepository(Protocol):
    async def list_current_documents(
        self,
        *,
        document_type: str | None,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[DocumentSummaryRecord], int]:
        """One row per type with an effective version, in `language` else `ru`, with the
        announced version as `upcoming`; and the total count."""
        ...

    async def get_document(self, document_id: UUID) -> DocumentDetailRecord | None:
        """The text with its version and the other languages; `None` for an unknown id or a
        draft."""
        ...

    async def list_versions(
        self,
        *,
        document_type: str | None,
        language: str,
        language_filter: bool,
        status: str | None,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[DocumentSummaryRecord], int]:
        """Announced, effective and superseded versions, never drafts, with the text in
        `language` (else `ru`). With `language_filter` only versions that have a text in
        `language` are returned. Sorted by `effective_at` or numerically by `version`."""
        ...


class LegalDocumentActivationRepository(Protocol):
    async def list_due_types(self, now: datetime) -> list[str]:
        """Document types with an `announced` version whose `effective_at` is reached."""
        ...

    async def lock_type(self, document_type: str) -> list[VersionRow]:
        """The `effective` and `announced` versions of a type, locked `FOR UPDATE` in ascending
        `version` order."""
        ...

    async def supersede(self, version_id: UUID, at: datetime) -> None: ...

    async def make_effective(self, version_id: UUID) -> None: ...
