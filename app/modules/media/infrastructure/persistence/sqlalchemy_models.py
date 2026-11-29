from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base
from app.modules.media.domain.enums import MediaStatus, MediaVisibility


class MediaObjectModel(Base):
    """One uploaded image and its processing state and visibility (media.md §2.1).

    `owner_user_id` and `hidden_by_action_id` are plain references to users and reports; no
    foreign key crosses a module.
    """

    __tablename__ = "media_objects"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('avatar', 'cover', 'event_photo', 'report_evidence', 'place_photo')",
            name="purpose",
        ),
        CheckConstraint("status IN ('uploading', 'ready', 'rejected')", name="status"),
        CheckConstraint(
            "rejection_reason IN ('too_large', 'unsupported_format', 'unreadable')",
            name="rejection_reason",
        ),
        CheckConstraint("visibility IN ('visible', 'hidden', 'removed')", name="visibility"),
        CheckConstraint(
            "declared_content_type IN ('image/jpeg', 'image/png', 'image/heic')",
            name="declared_content_type",
        ),
        CheckConstraint(
            "declared_size_bytes >= 1 AND declared_size_bytes <= "
            "CASE WHEN purpose = 'report_evidence' THEN 5242880 ELSE 10485760 END",
            name="declared_size_bytes",
        ),
        CheckConstraint("char_length(alt_text) <= 120", name="alt_text"),
        Index("ix_media_objects_owner", "owner_user_id", text("created_at DESC")),
        Index("ix_media_objects_status_created", "status", "created_at"),
        Index(
            "ix_media_objects_retain",
            "retain_until",
            postgresql_where=text("visibility <> 'visible'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(9),
        nullable=False,
        default=MediaStatus.UPLOADING.value,
        server_default=MediaStatus.UPLOADING.value,
    )
    rejection_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    visibility: Mapped[str] = mapped_column(
        String(7),
        nullable=False,
        default=MediaVisibility.VISIBLE.value,
        server_default=MediaVisibility.VISIBLE.value,
    )
    declared_content_type: Mapped[str] = mapped_column(String(10), nullable=False)
    declared_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    stored_content_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    alt_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    staging_key: Mapped[str] = mapped_column(String(512), nullable=False)
    object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    sha256: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by_action_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    retain_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    file_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MediaAttachmentModel(Base):
    """One owner reference to a media object; released rows stay as history (media.md §2.2)."""

    __tablename__ = "media_attachments"
    __table_args__ = (
        CheckConstraint(
            "owner_module IN ('users', 'events', 'reports', 'places')", name="owner_module"
        ),
        # NULLS NOT DISTINCT makes the index reject a repeated attach with a null `ref_id`.
        Index(
            "uq_media_attachments_active",
            "media_id",
            "owner_module",
            "ref_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_media_attachments_media", "media_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    media_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("media_objects.id"), nullable=False
    )
    owner_module: Mapped[str] = mapped_column(String(16), nullable=False)
    ref_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    attached_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

