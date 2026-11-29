from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base

DOCUMENT_TYPES_SQL = (
    "'terms_of_service', 'privacy_policy', 'personal_data_consent', 'consent_c2_location', "
    "'consent_c5_marketing', 'community_rules', 'organizer_terms', 'moderation_policy'"
)


class LegalDocumentVersionModel(Base):
    """One version of a legal document type (legal_documents.md §2.1)."""

    __tablename__ = "legal_document_versions"
    __table_args__ = (
        CheckConstraint(f"document_type IN ({DOCUMENT_TYPES_SQL})", name="document_type"),
        CheckConstraint("version ~ '^[0-9]+\\.[0-9]+$'", name="version"),
        CheckConstraint(
            "status IN ('draft', 'announced', 'effective', 'superseded')", name="status"
        ),
        CheckConstraint("status = 'draft' OR effective_at IS NOT NULL", name="effective_at_set"),
        UniqueConstraint(
            "document_type", "version", name="uq_legal_document_versions_type_version"
        ),
        Index(
            "uq_legal_document_versions_effective",
            "document_type",
            unique=True,
            postgresql_where=text("status = 'effective'"),
        ),
        Index(
            "uq_legal_document_versions_announced",
            "document_type",
            unique=True,
            postgresql_where=text("status = 'announced'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    document_type: Mapped[str] = mapped_column(String(24), nullable=False)
    version: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="draft", server_default="draft"
    )
    requires_reconsent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    announced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    announced_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class LegalDocumentTextModel(Base):
    """The text of a version in one language; `id` is the public `document_id`
    (legal_documents.md §2.2)."""

    __tablename__ = "legal_document_texts"
    __table_args__ = (
        CheckConstraint("language IN ('kk', 'ru', 'en')", name="language"),
        UniqueConstraint("version_id", "language", name="uq_legal_document_texts_version_language"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    version_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("legal_document_versions.id"), nullable=False
    )
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_authoritative: Mapped[bool] = mapped_column(
        Boolean, Computed("language IN ('kk', 'ru')", persisted=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
