"""auth_staff_credentials

The staff e-mail and password credentials of the Web Admin (auth.md §2.3; BRQ-13 4.3, A16, A17).
`user_id` points at users without a foreign key (AD-1). The e-mail is unique and lower-cased
(checked), and a partial index serves the lookup of a setup token by its hash.

Revision ID: 0014_auth_staff_credentials
Revises: 0013_users_template_retirement
Create Date: 2026-11-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_auth_staff_credentials"
down_revision: str | Sequence[str] | None = "0013_users_template_retirement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_staff_credentials",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("password_set_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("setup_token_hash", sa.CHAR(length=64), nullable=True),
        sa.Column("setup_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "failed_attempts", sa.SmallInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_emergency", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sign_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "email = lower(email)", name=op.f("ck_auth_staff_credentials_email_lower")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_auth_staff_credentials")),
        sa.UniqueConstraint("email", name="uq_auth_staff_credentials_email"),
    )
    op.create_index(
        "ix_auth_staff_credentials_setup_token",
        "auth_staff_credentials",
        ["setup_token_hash"],
        unique=False,
        postgresql_where=sa.text("setup_token_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_staff_credentials_setup_token",
        table_name="auth_staff_credentials",
        postgresql_where=sa.text("setup_token_hash IS NOT NULL"),
    )
    op.drop_table("auth_staff_credentials")
