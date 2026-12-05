"""requests schema

The two tables of requests.md §2: `requests` and `request_timeline_entries`, with their checks, the
unique `source_outbox_id`, the timeline cascade and the two indexes. Every user, event, case,
decision and export id is a plain reference. Additive only; the downgrade drops the tables.

Revision ID: 0030_requests_schema
Revises: 0029_blocks_schema
Create Date: 2026-12-02 12:40:36.357701
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_requests_schema"
down_revision: str | Sequence[str] | None = "0029_blocks_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("status_detail", sa.String(length=20), nullable=False),
        sa.Column("subject_kind", sa.String(length=7), nullable=False),
        sa.Column("subject_event_id", sa.Uuid(), nullable=True),
        sa.Column("subject_event_title", sa.String(length=80), nullable=True),
        sa.Column("case_number", sa.String(length=20), nullable=True),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason_code", sa.String(length=40), nullable=True),
        sa.Column("reply_outcome", sa.String(length=20), nullable=True),
        sa.Column("appeal_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("link_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("join_request_id", sa.Uuid(), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("decision_id", sa.Uuid(), nullable=True),
        sa.Column("export_id", sa.Uuid(), nullable=True),
        sa.Column("source_aggregate_seq", sa.BigInteger(), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "reply_outcome IN ('action_taken', 'no_violation_found')",
            name=op.f("ck_requests_reply_outcome"),
        ),
        sa.CheckConstraint(
            "status IN ('under_review', 'approved', 'rejected', 'cancelled', 'done')",
            name=op.f("ck_requests_status"),
        ),
        sa.CheckConstraint(
            "status_detail IN ('pending', 'approved', 'approved_waitlisted', 'declined', 'expired', 'cancelled', 'under_review', 'upheld', 'rejected', 'resolved', 'received', 'in_review', 'answered', 'closed', 'preparing', 'ready', 'applied', 'appealed', 'lifted')",
            name=op.f("ck_requests_status_detail"),
        ),
        sa.CheckConstraint(
            "subject_kind IN ('event', 'account', 'case')", name=op.f("ck_requests_subject_kind")
        ),
        sa.CheckConstraint(
            "type IN ('appeal', 'join_request', 'export', 'report', 'moderation_decision')",
            name=op.f("ck_requests_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requests")),
    )
    op.create_index("ix_requests_completed", "requests", ["completed_at"], unique=False)
    op.create_index(
        "ix_requests_user_status_created",
        "requests",
        ["user_id", "status", "created_at"],
        unique=False,
    )
    op.create_table(
        "request_timeline_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("status_detail", sa.String(length=20), nullable=False),
        sa.Column("note_code", sa.String(length=40), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_outbox_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status_detail IN ('pending', 'approved', 'approved_waitlisted', 'declined', 'expired', 'cancelled', 'under_review', 'upheld', 'rejected', 'resolved', 'received', 'in_review', 'answered', 'closed', 'preparing', 'ready', 'applied', 'appealed', 'lifted')",
            name=op.f("ck_request_timeline_entries_status_detail"),
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_request_timeline_entries_request_id_requests"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_timeline_entries")),
        sa.UniqueConstraint(
            "source_outbox_id", name=op.f("uq_request_timeline_entries_source_outbox_id")
        ),
    )
    op.create_index(
        "ix_request_timeline_entries_request",
        "request_timeline_entries",
        ["request_id", "occurred_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_request_timeline_entries_request", table_name="request_timeline_entries")
    op.drop_table("request_timeline_entries")
    op.drop_index("ix_requests_user_status_created", table_name="requests")
    op.drop_index("ix_requests_completed", table_name="requests")
    op.drop_table("requests")
