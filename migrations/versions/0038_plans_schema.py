"""plans schema

The two tables of plans.md §2: `plan_items` (the My events read model, one row per user, event
and role) and `plan_reminders` (r24 and r2, at most one scheduled row per user, event and kind),
with their checks and indexes. Every user, event and participation id is a plain reference with
no foreign key (BRQ-08 4.7). Additive only; the downgrade drops the tables.

Revision ID: 0038_plans_schema
Revises: 0037_event_photo_alt_optional
Create Date: 2026-12-05 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038_plans_schema"
down_revision: str | Sequence[str] | None = "0037_event_photo_alt_optional"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "plan_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=11), nullable=False),
        sa.Column("relation", sa.String(length=10), nullable=False),
        sa.Column("participation_id", sa.Uuid(), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_aggregate_seq", sa.BigInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "relation IN ('going', 'waitlisted', 'pending', 'organizing')",
            name=op.f("ck_plan_items_relation"),
        ),
        sa.CheckConstraint("role IN ('participant', 'organizer')", name=op.f("ck_plan_items_role")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_items")),
        sa.UniqueConstraint(
            "user_id", "event_id", "role", name=op.f("uq_plan_items_user_event_role")
        ),
    )
    op.create_index("ix_plan_items_event", "plan_items", ["event_id"], unique=False)
    op.create_index("ix_plan_items_user_end", "plan_items", ["user_id", "end_at"], unique=False)
    op.create_index("ix_plan_items_user_start", "plan_items", ["user_id", "start_at"], unique=False)
    op.create_table(
        "plan_reminders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=3), nullable=False),
        sa.Column("fire_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=9), server_default="scheduled", nullable=False),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        sa.Column("rescheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('r24', 'r2')", name=op.f("ck_plan_reminders_kind")),
        sa.CheckConstraint(
            "status IN ('scheduled', 'sent', 'cancelled')", name=op.f("ck_plan_reminders_status")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_reminders")),
    )
    op.create_index("ix_plan_reminders_event", "plan_reminders", ["event_id"], unique=False)
    op.create_index(
        "ix_plan_reminders_status_fire", "plan_reminders", ["status", "fire_at"], unique=False
    )
    op.create_index("ix_plan_reminders_user", "plan_reminders", ["user_id"], unique=False)
    op.create_index(
        "uq_plan_reminders_user_event_kind_scheduled",
        "plan_reminders",
        ["user_id", "event_id", "kind"],
        unique=True,
        postgresql_where=sa.text("status = 'scheduled'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_plan_reminders_user_event_kind_scheduled",
        table_name="plan_reminders",
        postgresql_where=sa.text("status = 'scheduled'"),
    )
    op.drop_index("ix_plan_reminders_user", table_name="plan_reminders")
    op.drop_index("ix_plan_reminders_status_fire", table_name="plan_reminders")
    op.drop_index("ix_plan_reminders_event", table_name="plan_reminders")
    op.drop_table("plan_reminders")
    op.drop_index("ix_plan_items_user_start", table_name="plan_items")
    op.drop_index("ix_plan_items_user_end", table_name="plan_items")
    op.drop_index("ix_plan_items_event", table_name="plan_items")
    op.drop_table("plan_items")
