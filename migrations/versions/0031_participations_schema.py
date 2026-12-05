"""participations schema

The seven tables of participations.md section 2: `participations`, `participation_event_counters`,
`waitlist_entries`, `attendance_confirmations`, `restriction_override_logs`,
`reliability_samples` and `reliability_restrictions`, with their checks, the partial unique
indexes (one active participation and one waiting entry per user and event) and the unique
`decision_id`. Foreign keys stay inside the module; every event, user and reports id is a plain
reference. Additive only; the downgrade drops the tables.

Revision ID: 0031_participations_schema
Revises: 0030_requests_schema
Create Date: 2026-12-02 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_participations_schema"
down_revision: str | Sequence[str] | None = "0030_requests_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.text("now()")


def _timestamp(name: str, *, default_now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=_NOW if default_now else None,
        nullable=not default_now,
    )


def upgrade() -> None:
    op.create_table(
        "participations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("join_path", sa.String(length=20), nullable=False),
        sa.Column(
            "via_reliability_restriction",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        _timestamp("requested_at"),
        sa.Column("decision", sa.String(length=10), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        _timestamp("decided_at"),
        sa.Column("expiry_reason", sa.String(length=15), nullable=True),
        _timestamp("joined_at"),
        _timestamp("left_at"),
        sa.Column("end_reason", sa.String(length=25), nullable=True),
        sa.Column("late_withdrawal", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _timestamp("created_at", default_now=True),
        _timestamp("updated_at", default_now=True),
        sa.CheckConstraint(
            "status IN ('going', 'pending', 'declined', 'expired', 'cancelled', 'left')",
            name=op.f("ck_participations_status"),
        ),
        sa.CheckConstraint(
            "join_path IN ('open', 'approval', 'scanner', 'waitlist_promotion', "
            "'organizer_promotion')",
            name=op.f("ck_participations_join_path"),
        ),
        sa.CheckConstraint(
            "decision IN ('approved', 'declined')", name=op.f("ck_participations_decision")
        ),
        sa.CheckConstraint(
            "expiry_reason IN ('event_started', 'event_cancelled')",
            name=op.f("ck_participations_expiry_reason"),
        ),
        sa.CheckConstraint(
            "end_reason IN ('self', 'released', 'removed_by_moderation', 'blocked', "
            "'account_closed')",
            name=op.f("ck_participations_end_reason"),
        ),
        sa.CheckConstraint(
            "status <> 'declined' OR decision IS NOT NULL",
            name=op.f("ck_participations_declined_decision"),
        ),
        sa.CheckConstraint(
            "status <> 'expired' OR expiry_reason IS NOT NULL",
            name=op.f("ck_participations_expired_reason"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_participations")),
    )
    op.create_index(
        "uq_participations_event_user_active",
        "participations",
        ["event_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('going', 'pending')"),
    )
    op.create_index(
        "ix_participations_event_status_joined",
        "participations",
        ["event_id", "status", "joined_at"],
        unique=False,
    )
    op.create_index(
        "ix_participations_user_status", "participations", ["user_id", "status"], unique=False
    )
    op.create_index(
        "ix_participations_event_pending_requested",
        "participations",
        ["event_id", "status", "requested_at"],
        unique=False,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_table(
        "participation_event_counters",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("organizer_id", sa.Uuid(), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("going_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("going_count_at_start", sa.Integer(), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        _timestamp("last_material_change_at"),
        sa.Column("joinable", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        _timestamp("start_processed_at"),
        _timestamp("cancelled_at"),
        _timestamp("updated_at", default_now=True),
        sa.CheckConstraint("capacity >= 2", name=op.f("ck_participation_event_counters_capacity")),
        sa.CheckConstraint(
            "going_count >= 0",
            name=op.f("ck_participation_event_counters_going_count_not_negative"),
        ),
        sa.CheckConstraint(
            "going_count <= capacity - 1", name=op.f("ck_participation_event_counters_going_count")
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_participation_event_counters")),
    )
    op.create_table(
        "waitlist_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("participation_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="waiting", nullable=False),
        sa.Column("is_priority", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _timestamp("created_at", default_now=True),
        _timestamp("ended_at"),
        sa.Column("close_reason", sa.String(length=15), nullable=True),
        sa.CheckConstraint(
            "status IN ('waiting', 'promoted', 'left', 'closed')",
            name=op.f("ck_waitlist_entries_status"),
        ),
        sa.CheckConstraint(
            "close_reason IN ('event_started', 'event_cancelled')",
            name=op.f("ck_waitlist_entries_close_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["participation_id"],
            ["participations.id"],
            name=op.f("fk_waitlist_entries_participation_id_participations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_waitlist_entries")),
    )
    op.create_index(
        "uq_waitlist_entries_event_user_waiting",
        "waitlist_entries",
        ["event_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.create_index(
        "ix_waitlist_entries_event_queue",
        "waitlist_entries",
        ["event_id", "status", sa.text("is_priority DESC"), "created_at"],
        unique=False,
    )
    op.create_table(
        "attendance_confirmations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participation_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        _timestamp("reset_at"),
        _timestamp("updated_at", default_now=True),
        sa.CheckConstraint(
            "status IN ('confirmed', 'reset')", name=op.f("ck_attendance_confirmations_status")
        ),
        sa.CheckConstraint(
            "source IN ('user', 'scanner')", name=op.f("ck_attendance_confirmations_source")
        ),
        sa.ForeignKeyConstraint(
            ["participation_id"],
            ["participations.id"],
            name=op.f("fk_attendance_confirmations_participation_id_participations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attendance_confirmations")),
        sa.UniqueConstraint(
            "participation_id", name=op.f("uq_attendance_confirmations_participation_id")
        ),
    )
    op.create_index(
        "ix_attendance_confirmations_event_status",
        "attendance_confirmations",
        ["event_id", "status"],
        unique=False,
    )
    op.create_table(
        "restriction_override_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organizer_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("participation_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=30), nullable=False),
        _timestamp("created_at", default_now=True),
        sa.CheckConstraint(
            "action IN ('approved_restricted_request', 'promoted_out_of_order')",
            name=op.f("ck_restriction_override_logs_action"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_restriction_override_logs")),
    )
    op.create_table(
        "reliability_samples",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("event_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attended", sa.Boolean(), nullable=False),
        sa.Column("counted", sa.Boolean(), nullable=False),
        _timestamp("updated_at", default_now=True),
        sa.PrimaryKeyConstraint("user_id", "event_id", name=op.f("pk_reliability_samples")),
    )
    op.create_index(
        "ix_reliability_samples_user_counted_start",
        "reliability_samples",
        ["user_id", "counted", sa.text("event_start_at DESC")],
        unique=False,
    )
    op.create_table(
        "reliability_restrictions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="active", nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("reason_code", sa.String(length=100), nullable=False),
        sa.Column("metric_percent", sa.Integer(), nullable=True),
        sa.Column("confirmations_count", sa.Integer(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
        _timestamp("ends_at"),
        _timestamp("lifted_at"),
        sa.Column("lift_reason", sa.String(length=20), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'lifted')", name=op.f("ck_reliability_restrictions_status")
        ),
        sa.CheckConstraint(
            "source IN ('automated', 'moderator')", name=op.f("ck_reliability_restrictions_source")
        ),
        sa.CheckConstraint(
            "lift_reason IN ('appeal_upheld', 'moderator_lifted', 'metric_recovered', 'expired')",
            name=op.f("ck_reliability_restrictions_lift_reason"),
        ),
        sa.CheckConstraint(
            "metric_percent IS NULL OR (metric_percent >= 0 AND metric_percent <= 100)",
            name=op.f("ck_reliability_restrictions_metric_percent"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reliability_restrictions")),
        sa.UniqueConstraint("decision_id", name=op.f("uq_reliability_restrictions_decision_id")),
    )
    op.create_index(
        "ix_reliability_restrictions_user_status",
        "reliability_restrictions",
        ["user_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_reliability_restrictions_user_status", table_name="reliability_restrictions")
    op.drop_table("reliability_restrictions")
    op.drop_index("ix_reliability_samples_user_counted_start", table_name="reliability_samples")
    op.drop_table("reliability_samples")
    op.drop_table("restriction_override_logs")
    op.drop_index("ix_attendance_confirmations_event_status", table_name="attendance_confirmations")
    op.drop_table("attendance_confirmations")
    op.drop_index("ix_waitlist_entries_event_queue", table_name="waitlist_entries")
    op.drop_index(
        "uq_waitlist_entries_event_user_waiting",
        table_name="waitlist_entries",
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.drop_table("waitlist_entries")
    op.drop_table("participation_event_counters")
    op.drop_index(
        "ix_participations_event_pending_requested",
        table_name="participations",
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.drop_index("ix_participations_user_status", table_name="participations")
    op.drop_index("ix_participations_event_status_joined", table_name="participations")
    op.drop_index(
        "uq_participations_event_user_active",
        table_name="participations",
        postgresql_where=sa.text("status IN ('going', 'pending')"),
    )
    op.drop_table("participations")
