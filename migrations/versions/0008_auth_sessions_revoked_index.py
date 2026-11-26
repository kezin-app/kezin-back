"""auth_sessions revoked_at index

The purge job `auth.purge_expired_sessions` (auth.md §7; Decision D-10) deletes sessions whose
`expires_at` or `revoked_at` is more than 30 days old. `ix_auth_sessions_expires` serves the
first condition; this partial index serves the second.

Revision ID: 0008_auth_sessions_revoked_index
Revises: 0007_auth_user_activity_days
Create Date: 2026-11-26 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_auth_sessions_revoked_index"
down_revision: str | Sequence[str] | None = "0007_auth_user_activity_days"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_auth_sessions_revoked",
        "auth_sessions",
        ["revoked_at"],
        unique=False,
        postgresql_where=sa.text("revoked_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_sessions_revoked",
        table_name="auth_sessions",
        postgresql_where=sa.text("revoked_at IS NOT NULL"),
    )
