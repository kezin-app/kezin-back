from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.legal_documents.domain.entities import (
    AdminVersionDetailRecord,
    AdminVersionRecord,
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


class LegalDocumentAdminRepository(Protocol):
    """Staff reads and writes of versions and texts, drafts included. Writes flush and never
    commit; the use case's unit of work commits."""

    async def list_versions(
        self, *, document_type: str | None, status: str | None, params: PaginationParams
    ) -> tuple[list[AdminVersionRecord], int]:
        """Every version, drafts included, sorted by `params.sort_key` (`created_at` or
        `effective_at`, nulls last; the caller has checked the key) with `id` as tie-break; and
        the total count."""
        ...

    async def get_version(self, version_id: UUID) -> AdminVersionDetailRecord | None:
        """The version with its texts ordered kk, ru, en; `None` for an unknown id."""
        ...

    async def lock_document_type(self, document_type: str) -> None:
        """Serialize the staff writes of one type until the transaction ends (advisory lock),
        so a version number or an announced slot is never claimed twice."""
        ...

    async def list_version_numbers(self, document_type: str) -> list[str]:
        """Every version number of the type, drafts included."""
        ...

    async def insert_draft(
        self,
        *,
        document_type: str,
        version: str,
        requires_reconsent: bool,
        created_by: UUID,
        created_at: datetime,
    ) -> UUID: ...

    async def lock_version(self, version_id: UUID) -> AdminVersionRecord | None:
        """The version row locked `FOR UPDATE`, with the languages it has a text in (texts are
        written only under this lock); `None` for an unknown id."""
        ...

    async def upsert_text(
        self,
        version_id: UUID,
        *,
        language: str,
        title: str,
        summary: str,
        body: str,
        updated_at: datetime,
    ) -> None:
        """Insert the text of `language`, or replace its title, summary and body; the text id
        (the public `document_id`) of an existing text is kept."""
        ...

    async def lock_live_versions(self, document_type: str) -> list[tuple[str, str]]:
        """`(status, version)` of the type's `effective` and `announced` versions, rows locked
        `FOR UPDATE` in ascending version order (the activation job's order)."""
        ...

    async def announce(
        self,
        version_id: UUID,
        *,
        announced_at: datetime,
        announced_by: UUID,
        effective_at: datetime,
        requires_reconsent: bool,
    ) -> None: ...

    async def publish(self, version_id: UUID, *, effective_at: datetime) -> None:
        """Make a draft `effective` at `effective_at`."""
        ...
