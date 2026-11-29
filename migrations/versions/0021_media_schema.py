"""media schema

`media_objects` and `media_attachments` (media.md §2.1, §2.2): purpose, status and visibility
checks, the owner, status and retention indexes, and the unique active-attachment index
(`NULLS NOT DISTINCT`, so a repeated attach with a null `ref_id` is rejected too).
`owner_user_id` and `hidden_by_action_id` are plain references; no foreign key crosses a module.
Additive only; the downgrade drops both tables.

Revision ID: 0021_media_schema
Revises: 0020_legal_documents_seed
Create Date: 2026-11-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_media_schema"
down_revision: str | Sequence[str] | None = "0020_legal_documents_seed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "media_objects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=9), server_default="uploading", nullable=False),
        sa.Column("rejection_reason", sa.String(length=20), nullable=True),
        sa.Column("visibility", sa.String(length=7), server_default="visible", nullable=False),
        sa.Column("declared_content_type", sa.String(length=10), nullable=False),
        sa.Column("declared_size_bytes", sa.Integer(), nullable=False),
        sa.Column("stored_content_type", sa.String(length=10), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("alt_text", sa.String(length=120), nullable=True),
        sa.Column("staging_key", sa.String(length=512), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=True),
        sa.Column("sha256", sa.CHAR(length=64), nullable=True),
        sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("hidden_by_action_id", sa.Uuid(), nullable=True),
        sa.Column("retain_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("file_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('avatar', 'cover', 'event_photo', 'report_evidence', 'place_photo')",
            name=op.f("ck_media_objects_purpose"),
        ),
        sa.CheckConstraint(
            "status IN ('uploading', 'ready', 'rejected')", name=op.f("ck_media_objects_status")
        ),
        sa.CheckConstraint(
            "rejection_reason IN ('too_large', 'unsupported_format', 'unreadable')",
            name=op.f("ck_media_objects_rejection_reason"),
        ),
        sa.CheckConstraint(
            "visibility IN ('visible', 'hidden', 'removed')",
            name=op.f("ck_media_objects_visibility"),
        ),
        sa.CheckConstraint(
            "declared_content_type IN ('image/jpeg', 'image/png', 'image/heic')",
            name=op.f("ck_media_objects_declared_content_type"),
        ),
        sa.CheckConstraint(
            "declared_size_bytes >= 1 AND declared_size_bytes <= "
            "CASE WHEN purpose = 'report_evidence' THEN 5242880 ELSE 10485760 END",
            name=op.f("ck_media_objects_declared_size_bytes"),
        ),
        sa.CheckConstraint("char_length(alt_text) <= 120", name=op.f("ck_media_objects_alt_text")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_objects")),
    )
    op.create_index(
        "ix_media_objects_owner", "media_objects", ["owner_user_id", sa.text("created_at DESC")]
    )
    op.create_index("ix_media_objects_status_created", "media_objects", ["status", "created_at"])
    op.create_index(
        "ix_media_objects_retain",
        "media_objects",
        ["retain_until"],
        postgresql_where=sa.text("visibility <> 'visible'"),
    )
    op.create_table(
        "media_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("owner_module", sa.String(length=16), nullable=False),
        sa.Column("ref_id", sa.Uuid(), nullable=True),
        sa.Column(
            "attached_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "owner_module IN ('users', 'events', 'reports', 'places')",
            name=op.f("ck_media_attachments_owner_module"),
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media_objects.id"],
            name=op.f("fk_media_attachments_media_id_media_objects"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_attachments")),
    )
    op.create_index(
        "uq_media_attachments_active",
        "media_attachments",
        ["media_id", "owner_module", "ref_id"],
        unique=True,
        postgresql_where=sa.text("released_at IS NULL"),
        postgresql_nulls_not_distinct=True,
    )
    op.create_index("ix_media_attachments_media", "media_attachments", ["media_id"])


def downgrade() -> None:
    op.drop_index("ix_media_attachments_media", table_name="media_attachments")
    op.drop_index("uq_media_attachments_active", table_name="media_attachments")
    op.drop_table("media_attachments")
    op.drop_index("ix_media_objects_retain", table_name="media_objects")
    op.drop_index("ix_media_objects_status_created", table_name="media_objects")
    op.drop_index("ix_media_objects_owner", table_name="media_objects")
    op.drop_table("media_objects")
