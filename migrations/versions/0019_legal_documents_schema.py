"""legal_documents schema

Story 6-1 of the legal_documents epic: `legal_document_versions` and `legal_document_texts`
(legal_documents.md §2) with the unique and partial unique constraints. `created_by` and
`announced_by` have no foreign key (staff ids belong to users).

Revision ID: 0019_legal_documents_schema
Revises: 0018_app_configs_seed
Create Date: 2026-11-29 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_legal_documents_schema"
down_revision: str | Sequence[str] | None = "0018_app_configs_seed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DOCUMENT_TYPES = (
    "'terms_of_service', 'privacy_policy', 'personal_data_consent', 'consent_c2_location', "
    "'consent_c5_marketing', 'community_rules', 'organizer_terms', 'moderation_policy'"
)


def upgrade() -> None:
    op.create_table(
        "legal_document_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_type", sa.String(length=24), nullable=False),
        sa.Column("version", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="draft", nullable=False),
        sa.Column(
            "requires_reconsent", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("announced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("announced_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"document_type IN ({_DOCUMENT_TYPES})",
            name=op.f("ck_legal_document_versions_document_type"),
        ),
        sa.CheckConstraint(
            "version ~ '^[0-9]+\\.[0-9]+$'", name=op.f("ck_legal_document_versions_version")
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'announced', 'effective', 'superseded')",
            name=op.f("ck_legal_document_versions_status"),
        ),
        sa.CheckConstraint(
            "status = 'draft' OR effective_at IS NOT NULL",
            name=op.f("ck_legal_document_versions_effective_at_set"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_legal_document_versions")),
        sa.UniqueConstraint(
            "document_type", "version", name="uq_legal_document_versions_type_version"
        ),
    )
    op.create_index(
        "uq_legal_document_versions_effective",
        "legal_document_versions",
        ["document_type"],
        unique=True,
        postgresql_where=sa.text("status = 'effective'"),
    )
    op.create_index(
        "uq_legal_document_versions_announced",
        "legal_document_versions",
        ["document_type"],
        unique=True,
        postgresql_where=sa.text("status = 'announced'"),
    )
    op.create_table(
        "legal_document_texts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "is_authoritative",
            sa.Boolean(),
            sa.Computed("language IN ('kk', 'ru')", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "language IN ('kk', 'ru', 'en')", name=op.f("ck_legal_document_texts_language")
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["legal_document_versions.id"],
            name=op.f("fk_legal_document_texts_version_id_legal_document_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_legal_document_texts")),
        sa.UniqueConstraint(
            "version_id", "language", name="uq_legal_document_texts_version_language"
        ),
    )


def downgrade() -> None:
    op.drop_table("legal_document_texts")
    op.drop_index("uq_legal_document_versions_announced", table_name="legal_document_versions")
    op.drop_index("uq_legal_document_versions_effective", table_name="legal_document_versions")
    op.drop_table("legal_document_versions")
