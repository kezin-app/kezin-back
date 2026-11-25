"""outbox

The platform tables of the transactional outbox (AD-4): events and job requests, the
per-subscriber inbox and the dead letters.

Revision ID: 0004_outbox
Revises: 0003_procrastinate_schema
Create Date: 2026-11-24 19:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_outbox"
down_revision: str | Sequence[str] | None = "0003_procrastinate_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "outbox_events",
        sa.Column("outbox_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("aggregate_type", sa.Text(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_seq", sa.BigInteger(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("schedule_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("queueing_lock", sa.Text(), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("version >= 1", name=op.f("ck_outbox_events_version_positive")),
        sa.CheckConstraint(
            "aggregate_seq >= 1", name=op.f("ck_outbox_events_aggregate_seq_positive")
        ),
        sa.PrimaryKeyConstraint("outbox_id", name=op.f("pk_outbox_events")),
        sa.UniqueConstraint(
            "aggregate_type",
            "aggregate_id",
            "aggregate_seq",
            name=op.f("uq_outbox_events_aggregate_type"),
        ),
    )
    op.create_index(
        "ix_outbox_events_undispatched",
        "outbox_events",
        ["occurred_at", "aggregate_seq"],
        unique=False,
        postgresql_where=sa.text("dispatched_at IS NULL"),
    )
    op.create_table(
        "event_inbox",
        sa.Column("subscriber", sa.Text(), nullable=False),
        sa.Column("outbox_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("subscriber", "outbox_id", name=op.f("pk_event_inbox")),
    )
    op.create_table(
        "outbox_dead_letters",
        sa.Column("subscriber", sa.Text(), nullable=False),
        sa.Column("outbox_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("dead_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("subscriber", "outbox_id", name=op.f("pk_outbox_dead_letters")),
    )


def downgrade() -> None:
    op.drop_table("outbox_dead_letters")
    op.drop_table("event_inbox")
    op.drop_index(
        "ix_outbox_events_undispatched",
        table_name="outbox_events",
        postgresql_where=sa.text("dispatched_at IS NULL"),
    )
    op.drop_table("outbox_events")
