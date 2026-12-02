"""users data subject requests

`user_data_subject_requests` (users.md §2.9): a request received outside the app that staff run
after the person reads back an SMS code (BRQ-13 S3 step 3, A12, R8). The partial unique index
allows one open request per user and kind. `received_via` also allows `phone_call` (the API
contract lists it; users.md §2.9 does not) and `failed_attempts` counts wrong codes so the fifth
one can reject the request; both are additions the contract notes name. Additive only; the
downgrade drops the table.

Revision ID: 0027_users_data_subject_requests
Revises: 0026_invitations_schema
Create Date: 2026-12-01 16:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_users_data_subject_requests"
down_revision: str | Sequence[str] | None = "0026_invitations_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_data_subject_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("received_via", sa.String(length=16), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("challenge_id", sa.Uuid(), nullable=True),
        sa.Column("verification_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("export_id", sa.Uuid(), nullable=True),
        sa.Column("deletion_id", sa.Uuid(), nullable=True),
        sa.Column("failed_attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('export', 'deletion')", name=op.f("ck_user_data_subject_requests_kind")
        ),
        sa.CheckConstraint(
            "status IN ('awaiting_verification', 'verified', 'executed', 'rejected')",
            name=op.f("ck_user_data_subject_requests_status"),
        ),
        sa.CheckConstraint(
            "received_via IN ('email', 'letter', 'phone_call', 'other')",
            name=op.f("ck_user_data_subject_requests_received_via"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_user_data_subject_requests_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["export_id"],
            ["user_data_exports.id"],
            name=op.f("fk_user_data_subject_requests_export_id_user_data_exports"),
        ),
        sa.ForeignKeyConstraint(
            ["deletion_id"],
            ["user_deletions.id"],
            name=op.f("fk_user_data_subject_requests_deletion_id_user_deletions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_data_subject_requests")),
    )
    op.create_index(
        "uq_user_data_subject_requests_open",
        "user_data_subject_requests",
        ["user_id", "kind"],
        unique=True,
        postgresql_where=sa.text("status IN ('awaiting_verification', 'verified')"),
    )
    op.create_index(
        "ix_user_data_subject_requests_user_created",
        "user_data_subject_requests",
        ["user_id", sa.text("created_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_user_data_subject_requests_user_created", table_name="user_data_subject_requests"
    )
    op.drop_index("uq_user_data_subject_requests_open", table_name="user_data_subject_requests")
    op.drop_table("user_data_subject_requests")
