"""auth_user_activity_days

The daily active-user record of auth.md §2.4 (admin-surface CR 9; BRQ-13 S4): one row per app
user and Asia/Almaty day. `user_id` has no foreign key to users (AD-1).

Revision ID: 0007_auth_user_activity_days
Revises: 0006_auth_sessions_previous_hash
Create Date: 2026-11-25 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_auth_user_activity_days"
down_revision: str | Sequence[str] | None = "0006_auth_sessions_previous_hash"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_user_activity_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("is_kz", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("day", "user_id", name=op.f("pk_auth_user_activity_days")),
    )


def downgrade() -> None:
    op.drop_table("auth_user_activity_days")
