"""auth_sessions_previous_hash

Index for the refresh-token reuse lookup by `previous_refresh_token_hash` (D-10), so an
unknown refresh token does not scan `auth_sessions`.

Revision ID: 0006_auth_sessions_previous_hash
Revises: 0005_auth_identities_sessions
Create Date: 2026-11-25 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_auth_sessions_previous_hash"
down_revision: str | Sequence[str] | None = "0005_auth_identities_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_auth_sessions_previous_refresh_hash",
        "auth_sessions",
        ["previous_refresh_token_hash"],
        unique=False,
        postgresql_where=sa.text("previous_refresh_token_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_sessions_previous_refresh_hash",
        table_name="auth_sessions",
        postgresql_where=sa.text("previous_refresh_token_hash IS NOT NULL"),
    )
