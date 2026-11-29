from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.pagination.schemas import PaginationMeta
from app.modules.legal_documents.application.dto import DocumentDto, DocumentPageDto
from app.modules.legal_documents.domain.entities import (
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
