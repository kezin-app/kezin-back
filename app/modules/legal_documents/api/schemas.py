from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.common.pagination.schemas import PaginatedResponse, PaginationMeta
from app.modules.legal_documents.application.dto import DocumentDto, DocumentPageDto
from app.modules.legal_documents.domain.entities import (
    AdminTextRecord,
    AdminVersionDetailRecord,
    AdminVersionRecord,
    DocumentSummaryRecord,
    TranslationRecord,
    UpcomingRecord,
)

# Contract schemas of legal_documents.yaml; class names match the component names.


class LegalDocumentType(StrEnum):
    TERMS_OF_SERVICE = "terms_of_service"
    PRIVACY_POLICY = "privacy_policy"
    PERSONAL_DATA_CONSENT = "personal_data_consent"
    CONSENT_C2_LOCATION = "consent_c2_location"
    CONSENT_C5_MARKETING = "consent_c5_marketing"
    COMMUNITY_RULES = "community_rules"
    ORGANIZER_TERMS = "organizer_terms"
    MODERATION_POLICY = "moderation_policy"


class Language(StrEnum):
    RU = "ru"
    KK = "kk"
    EN = "en"


class LegalDocumentStatus(StrEnum):
    ANNOUNCED = "announced"
    EFFECTIVE = "effective"
    SUPERSEDED = "superseded"


_VERSION_PATTERN = r"^\d+\.\d+$"


class LegalDocumentUpcoming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    version: str = Field(..., pattern=_VERSION_PATTERN)
    announced_at: datetime
    effective_at: datetime = Field(..., description="At least announced_at + 10 calendar days.")
    requires_reconsent: bool

    @classmethod
    def from_record(cls, record: UpcomingRecord) -> LegalDocumentUpcoming:
        return cls(
            document_id=record.document_id,
            version=record.version,
            announced_at=record.announced_at,
            effective_at=record.effective_at,
            requires_reconsent=record.requires_reconsent,
        )


class LegalDocumentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    document_type: LegalDocumentType
    language: Language
    version: str = Field(..., pattern=_VERSION_PATTERN)
    status: LegalDocumentStatus
    title: str
    effective_at: datetime
    is_authoritative: bool = Field(
        ..., description="True for kk and ru; false for the EN courtesy translation."
    )
    upcoming: LegalDocumentUpcoming | None = Field(
        ..., description="The announced next version, if any."
    )

    @classmethod
    def from_record(cls, record: DocumentSummaryRecord) -> LegalDocumentSummary:
        return cls(
            document_id=record.document_id,
            document_type=LegalDocumentType(record.document_type),
            language=Language(record.language),
            version=record.version,
            status=LegalDocumentStatus(record.status),
            title=record.title,
            effective_at=record.effective_at,
            is_authoritative=record.is_authoritative,
            upcoming=None
            if record.upcoming is None
            else LegalDocumentUpcoming.from_record(record.upcoming),
        )


class LegalDocumentPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[LegalDocumentSummary]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: DocumentPageDto) -> LegalDocumentPageResponse:
        return cls(
            items=[LegalDocumentSummary.from_record(item) for item in dto.items],
            pagination=dto.pagination,
        )


class LegalDocumentTranslation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Language
    document_id: UUID
    is_authoritative: bool

    @classmethod
    def from_record(cls, record: TranslationRecord) -> LegalDocumentTranslation:
        return cls(
            language=Language(record.language),
            document_id=record.document_id,
            is_authoritative=record.is_authoritative,
        )


class LegalDocumentOperator(BaseModel):
    """Party to the offer and personal-data operator. Trace BRQ-14 R5."""

    model_config = ConfigDict(extra="forbid")

    name: str
    contact_email: str = Field(..., json_schema_extra={"format": "email"})


class LegalDocumentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    document_type: LegalDocumentType
    language: Language
    version: str = Field(..., pattern=_VERSION_PATTERN)
    status: LegalDocumentStatus
    title: str
    summary: str = Field(..., description="Short summary of key terms, shown first (Markdown).")
    body: str = Field(..., description="Full text (Markdown).")
    announced_at: datetime | None
    effective_at: datetime
    superseded_at: datetime | None
    requires_reconsent: bool
    is_authoritative: bool
    prevailing_language: Literal["kk"] = Field(
        ..., description="The Kazakh text prevails on discrepancy."
    )
    translations: list[LegalDocumentTranslation] = Field(
        ..., description="The same version in the other languages."
    )
    operator: LegalDocumentOperator

    @classmethod
    def from_dto(cls, dto: DocumentDto) -> LegalDocumentResponse:
        document = dto.document
        return cls(
            document_id=document.document_id,
            document_type=LegalDocumentType(document.document_type),
            language=Language(document.language),
            version=document.version,
            status=LegalDocumentStatus(document.status),
            title=document.title,
            summary=document.summary,
            body=document.body,
            announced_at=document.announced_at,
            effective_at=document.effective_at,
            superseded_at=document.superseded_at,
            requires_reconsent=document.requires_reconsent,
            is_authoritative=document.is_authoritative,
            prevailing_language="kk",
            translations=[
                LegalDocumentTranslation.from_record(item) for item in document.translations
            ],
            operator=LegalDocumentOperator(
                name=dto.operator.name, contact_email=dto.operator.contact_email
            ),
        )


# Admin schemas of legal_documents.admin.yaml (BRQ-14 4.6, 4.7; BRQ-13 R6).


class AdminLegalDocumentStatus(StrEnum):
    DRAFT = "draft"
    ANNOUNCED = "announced"
    EFFECTIVE = "effective"
    SUPERSEDED = "superseded"


class AdminLegalDocumentVersionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: LegalDocumentType
    version: str = Field(..., pattern=_VERSION_PATTERN, max_length=10)
    requires_reconsent: bool

    @field_validator("version")
    @classmethod
    def _ascii_digits(cls, value: str) -> str:
        # The pattern's \d matches any Unicode digit; versions are compared as ASCII numbers.
        if not value.isascii():
            raise ValueError("version must use the digits 0-9")
        return value


class AdminLegalDocumentAnnounceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_at: AwareDatetime
    requires_reconsent: bool


class AdminLegalDocumentTextUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)
    summary: str = Field(..., min_length=1, max_length=5000)
    body: str = Field(..., min_length=1, max_length=500000)


class AdminLegalDocumentVersionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID
    document_type: LegalDocumentType
    version: str = Field(..., pattern=_VERSION_PATTERN)
    status: AdminLegalDocumentStatus
    requires_reconsent: bool
    languages: list[Language]
    announced_at: datetime | None
    effective_at: datetime | None
    superseded_at: datetime | None
    created_at: datetime

    @classmethod
    def from_record(cls, record: AdminVersionRecord) -> AdminLegalDocumentVersionSummary:
        return cls(
            version_id=record.id,
            document_type=LegalDocumentType(record.document_type),
            version=record.version,
            status=AdminLegalDocumentStatus(record.status),
            requires_reconsent=record.requires_reconsent,
            languages=[Language(language) for language in record.languages],
            announced_at=record.announced_at,
            effective_at=record.effective_at,
            superseded_at=record.superseded_at,
            created_at=record.created_at,
        )


class AdminLegalDocumentText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID = Field(
        ..., description="Public id of this language text (consent screens link to it)."
    )
    language: Language
    title: str = Field(..., min_length=1, max_length=200)
    summary: str = Field(..., min_length=1)
    body: str = Field(..., min_length=1)
    is_authoritative: bool
    updated_at: datetime

    @classmethod
    def from_record(cls, record: AdminTextRecord) -> AdminLegalDocumentText:
        return cls(
            document_id=record.document_id,
            language=Language(record.language),
            title=record.title,
            summary=record.summary,
            body=record.body,
            is_authoritative=record.is_authoritative,
            updated_at=record.updated_at,
        )


class AdminLegalDocumentVersionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: AdminLegalDocumentVersionSummary
    texts: list[AdminLegalDocumentText]

    @classmethod
    def from_record(cls, record: AdminVersionDetailRecord) -> AdminLegalDocumentVersionResponse:
        return cls(
            version=AdminLegalDocumentVersionSummary.from_record(record.version),
            texts=[AdminLegalDocumentText.from_record(text) for text in record.texts],
        )


class AdminLegalDocumentVersionPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminLegalDocumentVersionSummary]
    pagination: PaginationMeta

    @classmethod
    def from_page(
        cls, page: PaginatedResponse[AdminVersionRecord]
    ) -> AdminLegalDocumentVersionPageResponse:
        return cls(
            items=[AdminLegalDocumentVersionSummary.from_record(item) for item in page.items],
            pagination=page.pagination,
        )
