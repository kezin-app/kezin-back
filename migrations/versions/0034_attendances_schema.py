"""attendances schema

The three tables of attendances.md §2: `attendance_event_states`, `attendance_records` and
`attendance_correction_logs`, with their checks, the partial unique index of one active record per
person per event and the indexes. The only foreign key is inside the module (log to record); every
event, user and reports id is a plain reference. No location column (BRQ-06 4.9). Additive only;
the downgrade drops the tables.

Revision ID: 0034_attendances_schema
Revises: 0033_reports_reply_seed
Create Date: 2026-12-02 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_attendances_schema"
down_revision: str | Sequence[str] | None = "0033_reports_reply_seed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_METHODS = "'qr', 'checkoff', 'moderator', 'author'"


def upgrade() -> None:
    op.create_table(
        "attendance_event_states",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("organizer_id", sa.Uuid(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("qr_key_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "recording_status", sa.String(length=12), server_default="pending", nullable=False
        ),
        sa.Column("confirmations_count", sa.Integer(), nullable=True),
        sa.Column("author_record_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "recording_status IN ('pending', 'recorded', 'not_recorded')",
            name=op.f("ck_attendance_event_states_recording_status"),
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_attendance_event_states")),
    )
    op.create_index(
        "ix_attendance_event_states_organizer_status",
        "attendance_event_states",
        ["organizer_id", "recording_status"],
        unique=False,
    )
    op.create_index(
        "ix_attendance_event_states_status_end",
        "attendance_event_states",
        ["recording_status", "end_at"],
        unique=False,
    )
    op.create_table(
        "attendance_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("is_author", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("methods", sa.ARRAY(sa.String(length=10)), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "NOT ('author' = ANY(methods)) OR is_author",
            name=op.f("ck_attendance_records_author_method"),
        ),
        sa.CheckConstraint(
            f"methods <@ ARRAY[{_METHODS}]::varchar[]",
            name=op.f("ck_attendance_records_methods_known"),
        ),
        sa.CheckConstraint(
            "cardinality(methods) >= 1", name=op.f("ck_attendance_records_methods_not_empty")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attendance_records")),
    )
    op.create_index(
        "ix_attendance_records_event_author_active",
        "attendance_records",
        ["event_id", "is_author"],
        unique=False,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "ix_attendance_records_user_active",
        "attendance_records",
        ["user_id"],
        unique=False,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "uq_attendance_records_event_user_active",
        "attendance_records",
        ["event_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_table(
        "attendance_correction_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("record_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("actor_kind", sa.String(length=12), nullable=False),
        sa.Column("action", sa.String(length=6), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('add', 'remove')", name=op.f("ck_attendance_correction_logs_action")
        ),
        sa.CheckConstraint(
            "actor_kind IN ('participant', 'organizer', 'moderator', 'system')",
            name=op.f("ck_attendance_correction_logs_actor_kind"),
        ),
        sa.CheckConstraint(
            f"method IN ({_METHODS})", name=op.f("ck_attendance_correction_logs_method")
        ),
        sa.CheckConstraint(
            "actor_kind <> 'moderator' OR reason IS NOT NULL",
            name=op.f("ck_attendance_correction_logs_moderator_reason"),
        ),
        sa.CheckConstraint(
            "reason IS NULL OR char_length(reason) BETWEEN 5 AND 500",
            name=op.f("ck_attendance_correction_logs_reason_length"),
        ),
        sa.ForeignKeyConstraint(
            ["record_id"],
            ["attendance_records.id"],
            name=op.f("fk_attendance_correction_logs_record_id_attendance_records"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attendance_correction_logs")),
    )
    op.create_index(
        "ix_attendance_correction_logs_event",
        "attendance_correction_logs",
        ["event_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_attendance_correction_logs_record",
        "attendance_correction_logs",
        ["record_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_correction_logs_record", table_name="attendance_correction_logs")
    op.drop_index("ix_attendance_correction_logs_event", table_name="attendance_correction_logs")
    op.drop_table("attendance_correction_logs")
    op.drop_index(
        "uq_attendance_records_event_user_active",
        table_name="attendance_records",
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.drop_index(
        "ix_attendance_records_user_active",
        table_name="attendance_records",
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.drop_index(
        "ix_attendance_records_event_author_active",
        table_name="attendance_records",
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.drop_table("attendance_records")
    op.drop_index("ix_attendance_event_states_status_end", table_name="attendance_event_states")
    op.drop_index(
        "ix_attendance_event_states_organizer_status", table_name="attendance_event_states"
    )
    op.drop_table("attendance_event_states")
