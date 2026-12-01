"""blocks schema

The blocks contract schema (blocks.md §2.1): the `block` table, one row per blocker and blocked
pair. `uq_block_pair` is the only lock a concurrent block needs, `ck_block_not_self` refuses a
self-block, and the two indexes serve "who blocked me" (feed filter) and Settings → Blocked users.
There is no foreign key: `blocker_id` and `blocked_id` belong to users. Rows are hard-deleted.

The downgrade drops the table.

Revision ID: 0026_blocks_schema
Revises: 0025_events_schema
Create Date: 2026-12-01 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_blocks_schema"
down_revision: str | Sequence[str] | None = "0025_events_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "block",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("blocker_id", sa.Uuid(), nullable=False),
        sa.Column("blocked_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("blocked_id <> blocker_id", name=op.f("ck_block_not_self")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_block")),
        sa.UniqueConstraint("blocker_id", "blocked_id", name="uq_block_pair"),
    )
    op.create_index("ix_block_blocked", "block", ["blocked_id"])
    op.create_index(
        "ix_block_blocker_created",
        "block",
        ["blocker_id", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_table("block")
