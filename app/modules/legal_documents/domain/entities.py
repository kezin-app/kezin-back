from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class CurrentVersionRecord:
    """The effective version of a type and the text in the requested language."""

    document_type: str
    version: str
    effective_at: datetime
    requires_reconsent: bool
    text_id: UUID
    title: str


@dataclass(frozen=True)
class UpcomingRecord:
    """The announced next version of a type, with its text id in the answered language."""

    document_id: UUID
    version: str
    announced_at: datetime
    effective_at: datetime
    requires_reconsent: bool


@dataclass(frozen=True)
class DocumentSummaryRecord:
    document_id: UUID  # the text id
    document_type: str
    language: str  # the language of the text answered (ru when the requested one is missing)
    version: str
    status: str
    title: str
    effective_at: datetime
    is_authoritative: bool
    upcoming: UpcomingRecord | None


@dataclass(frozen=True)
class TranslationRecord:
    language: str
    document_id: UUID
    is_authoritative: bool


@dataclass(frozen=True)
class DocumentDetailRecord:
    document_id: UUID
    document_type: str
    language: str
    version: str
    status: str
    title: str
    summary: str
    body: str
    announced_at: datetime | None
    effective_at: datetime
    superseded_at: datetime | None
    requires_reconsent: bool
    is_authoritative: bool
    translations: tuple[TranslationRecord, ...]


@dataclass(frozen=True)
class VersionRow:
    """A `legal_document_versions` row as the lifecycle operations read it."""

    id: UUID
    document_type: str
    version: str
    status: str
    requires_reconsent: bool
    effective_at: datetime | None


@dataclass(frozen=True)
class AdminVersionRecord:
    """A version as staff see it, drafts included, with the languages it has a text in."""

    id: UUID
    document_type: str
    version: str
    status: str
    requires_reconsent: bool
    languages: tuple[str, ...]
    announced_at: datetime | None
    effective_at: datetime | None
    superseded_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class AdminTextRecord:
    document_id: UUID
    language: str
    title: str
    summary: str
    body: str
    is_authoritative: bool
    updated_at: datetime


@dataclass(frozen=True)
class AdminVersionDetailRecord:
    version: AdminVersionRecord
    texts: tuple[AdminTextRecord, ...]
