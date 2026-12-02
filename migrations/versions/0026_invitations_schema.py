"""invitations schema

The four tables of invitations.md §2: `private_links`, `private_link_redemptions`, `invitations`
and `invitation_cooldowns`, with their checks, the partial unique index of one active link per
event and the unique `(event_id, sender_id, recipient_id)`. Foreign keys stay inside the module;
every event, user and reports id is a plain reference. Additive only; the downgrade drops the
tables.

Revision ID: 0026_invitations_schema
Revises: 0025_events_schema
Create Date: 2026-12-01 11:23:34.056927
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_invitations_schema"
down_revision: str | Sequence[str] | None = "0025_events_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "invitation_cooldowns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="active", nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column(
            "applied_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lift_reason", sa.String(length=20), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "source IN ('automated', 'moderator')", name=op.f("ck_invitation_cooldowns_source")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'ended')", name=op.f("ck_invitation_cooldowns_status")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitation_cooldowns")),
        sa.UniqueConstraint("decision_id", name=op.f("uq_invitation_cooldowns_decision_id")),
    )
    op.create_index(
        "ix_invitation_cooldowns_user_status",
        "invitation_cooldowns",
        ["user_id", "status"],
        unique=False,
    )
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("sender_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="sent", nullable=False),
        sa.Column("delivered", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("sender_local_date", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report_case_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "status IN ('sent', 'accepted', 'declined', 'reported')",
            name=op.f("ck_invitations_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitations")),
        sa.UniqueConstraint(
            "event_id", "sender_id", "recipient_id", name=op.f("uq_invitations_event_id")
        ),
    )
    op.create_index(
        "ix_invitations_recipient_delivered",
        "invitations",
        ["recipient_id", "status"],
        unique=False,
        postgresql_where=sa.text("delivered"),
    )
    op.create_index(
        "ix_invitations_sender_local_date",
        "invitations",
        ["sender_id", "sender_local_date"],
        unique=False,
    )
    op.create_index(
        "ix_invitations_sender_reported",
        "invitations",
        ["sender_id", "status", "decided_at"],
        unique=False,
        postgresql_where=sa.text("status = 'reported'"),
    )
    op.create_table(
        "private_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="active", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("uses_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_reason", sa.String(length=15), nullable=True),
        sa.Column("replaced_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "expired_reason IN ('expires_at', 'max_uses', 'event_started', 'event_cancelled')",
            name=op.f("ck_private_links_expired_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'revoked', 'expired', 'replaced')",
            name=op.f("ck_private_links_status"),
        ),
        sa.CheckConstraint(
            "max_uses IS NULL OR max_uses >= 1", name=op.f("ck_private_links_max_uses")
        ),
        sa.CheckConstraint(
            "max_uses IS NULL OR uses_count <= max_uses", name=op.f("ck_private_links_uses_count")
        ),
        sa.ForeignKeyConstraint(
            ["replaced_by_id"],
            ["private_links.id"],
            name=op.f("fk_private_links_replaced_by_id_private_links"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_private_links")),
    )
    op.create_index(
        "uq_private_links_event_active",
        "private_links",
        ["event_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "private_link_redemptions",
        sa.Column("private_link_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column(
            "redeemed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("join_counted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["private_link_id"],
            ["private_links.id"],
            name=op.f("fk_private_link_redemptions_private_link_id_private_links"),
        ),
        sa.PrimaryKeyConstraint(
            "private_link_id", "user_id", name=op.f("pk_private_link_redemptions")
        ),
    )
    op.create_index(
        "ix_private_link_redemptions_user_event",
        "private_link_redemptions",
        ["user_id", "event_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_private_link_redemptions_user_event", table_name="private_link_redemptions")
    op.drop_table("private_link_redemptions")
    op.drop_index(
        "uq_private_links_event_active",
        table_name="private_links",
        postgresql_where=sa.text("status = 'active'"),
    )
    op.drop_table("private_links")
    op.drop_index(
        "ix_invitations_sender_reported",
        table_name="invitations",
        postgresql_where=sa.text("status = 'reported'"),
    )
    op.drop_index("ix_invitations_sender_local_date", table_name="invitations")
    op.drop_index(
        "ix_invitations_recipient_delivered",
        table_name="invitations",
        postgresql_where=sa.text("delivered"),
    )
    op.drop_table("invitations")
    op.drop_index("ix_invitation_cooldowns_user_status", table_name="invitation_cooldowns")
    op.drop_table("invitation_cooldowns")
