"""analytics schema

The seven tables of analytics.md §2: the per-day counters with their unique expression index (the
nullable dimensions are part of the key), the per-event and weekly metrics, the single metrics
state row (seeded), the regulator daily and monthly counts and the threshold alerts. No table
holds a user, device, install, address, phone, name or coordinates, and there is no foreign key
(`category_id` belongs to catalogs, `event_id` to events). Additive only; the downgrade drops the
tables.

Revision ID: 0036_analytics_schema
Revises: 0035_notifications_schema
Create Date: 2026-12-02 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036_analytics_schema"
down_revision: str | Sequence[str] | None = "0035_notifications_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analytics_daily_counters",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=16), nullable=False),
        sa.Column("platform", sa.String(length=8), nullable=True),
        sa.Column("app_version", sa.String(length=20), nullable=True),
        sa.Column("screen", sa.String(length=40), nullable=True),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("event_type", sa.String(length=8), nullable=True),
        sa.Column("count", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "name IN ('screen_view', 'event_view', 'join', 'confirm', 'attend', 'create', "
            "'publish', 'report', 'share_opened')",
            name=op.f("ck_analytics_daily_counters_name"),
        ),
        sa.CheckConstraint(
            "platform IN ('ios', 'android', 'web')",
            name=op.f("ck_analytics_daily_counters_platform"),
        ),
        sa.CheckConstraint(
            "event_type IN ('public', 'private')",
            name=op.f("ck_analytics_daily_counters_event_type"),
        ),
        sa.CheckConstraint("count >= 0", name=op.f("ck_analytics_daily_counters_count")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analytics_daily_counters")),
    )
    op.create_index(
        "uq_analytics_daily_counters_dims",
        "analytics_daily_counters",
        [
            "day",
            "name",
            sa.text("coalesce(platform, '')"),
            sa.text("coalesce(app_version, '')"),
            sa.text("coalesce(screen, '')"),
            sa.text("coalesce(category_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            sa.text("coalesce(event_type, '')"),
        ],
        unique=True,
    )

    op.create_table(
        "analytics_event_metrics",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(length=8), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column(
            "recording_status",
            sa.String(length=12),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("participant_records", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("author_record", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("confirmations", sa.Integer(), nullable=True),
        sa.Column("attendance_rate_percent", sa.SmallInteger(), nullable=True),
        sa.Column("participants_at_start", sa.Integer(), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("fill_rate_percent", sa.SmallInteger(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "type IN ('public', 'private')", name=op.f("ck_analytics_event_metrics_type")
        ),
        sa.CheckConstraint(
            "recording_status IN ('pending', 'recorded', 'not_recorded')",
            name=op.f("ck_analytics_event_metrics_recording_status"),
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_analytics_event_metrics")),
    )
    op.create_index("ix_analytics_event_metrics_start_at", "analytics_event_metrics", ["start_at"])
    op.create_index(
        "ix_analytics_event_metrics_week_status",
        "analytics_event_metrics",
        ["week_start", "recording_status"],
    )

    op.create_table(
        "analytics_weekly_metrics",
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("weekly_attended_participations", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("week_start", name=op.f("pk_analytics_weekly_metrics")),
    )

    op.create_table(
        "analytics_metrics_state",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("last_recalculated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("id = 1", name=op.f("ck_analytics_metrics_state_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analytics_metrics_state")),
    )
    op.execute("INSERT INTO analytics_metrics_state (id) VALUES (1)")

    op.create_table(
        "analytics_kz_daily_counts",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("guest_estimate", sa.Integer(), nullable=True),
        sa.Column("method_version", sa.String(length=20), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("count >= 0", name=op.f("ck_analytics_kz_daily_counts_count")),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_analytics_kz_daily_counts")),
    )

    op.create_table(
        "analytics_kz_monthly_counts",
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("unique_users", sa.Integer(), nullable=False),
        sa.Column("average_daily", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("method_version", sa.String(length=20), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("month", name=op.f("pk_analytics_kz_monthly_counts")),
    )

    op.create_table(
        "analytics_threshold_alerts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("measured_value", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("alerted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('daily_users_80000')", name=op.f("ck_analytics_threshold_alerts_kind")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analytics_threshold_alerts")),
    )


def downgrade() -> None:
    op.drop_table("analytics_threshold_alerts")
    op.drop_table("analytics_kz_monthly_counts")
    op.drop_table("analytics_kz_daily_counts")
    op.drop_table("analytics_metrics_state")
    op.drop_table("analytics_weekly_metrics")
    op.drop_table("analytics_event_metrics")
    op.drop_table("analytics_daily_counters")
