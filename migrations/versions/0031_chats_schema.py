"""chats schema

The three tables of chats.md §2: `chats`, `chat_messages` and `chat_read_markers`, with their
checks, the closing-job partial index, the history index and the partial unique
`(author_id, client_message_id)` guard. Foreign keys stay inside the module; the event, the
organizer, the authors and the moderation case are plain references. Additive only; the
downgrade drops the tables.

Revision ID: 0031_chats_schema
Revises: 0030_requests_schema
Create Date: 2026-12-02 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_chats_schema"
down_revision: str | Sequence[str] | None = "0030_requests_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chats",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("organizer_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("event_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_only_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_only_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('open', 'read_only', 'deleted')", name=op.f("ck_chats_state")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chats")),
        sa.UniqueConstraint("event_id", name=op.f("uq_chats_event_id")),
    )
    op.create_index(
        "ix_chats_state_read_only_at",
        "chats",
        ["state", "read_only_at"],
        unique=False,
        postgresql_where=sa.text("state = 'open'"),
    )
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=True),
        sa.Column("system_event", sa.String(length=32), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("contains_link", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("client_message_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="sent", nullable=False),
        sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("moderation_case_id", sa.Uuid(), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('user', 'system')", name=op.f("ck_chat_messages_kind")),
        sa.CheckConstraint(
            "status IN ('sent', 'hidden_pending_review', 'removed_by_moderator')",
            name=op.f("ck_chat_messages_status"),
        ),
        sa.CheckConstraint(
            "system_event IS NULL OR system_event IN ('event_cancelled')",
            name=op.f("ck_chat_messages_event"),
        ),
        sa.CheckConstraint(
            "(kind = 'user' AND author_id IS NOT NULL AND text IS NOT NULL"
            " AND char_length(btrim(text)) BETWEEN 1 AND 2000 AND system_event IS NULL)"
            " OR (kind = 'system' AND author_id IS NULL AND text IS NULL"
            " AND system_event IS NOT NULL)",
            name=op.f("ck_chat_messages_shape"),
        ),
        sa.ForeignKeyConstraint(
            ["chat_id"],
            ["chats.id"],
            name=op.f("fk_chat_messages_chat_id_chats"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
    )
    op.create_index(
        "ix_chat_messages_chat_created",
        "chat_messages",
        ["chat_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ux_chat_messages_author_client",
        "chat_messages",
        ["author_id", "client_message_id"],
        unique=True,
        postgresql_where=sa.text("client_message_id IS NOT NULL"),
    )
    op.create_index(
        "ix_chat_messages_author_created",
        "chat_messages",
        ["author_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "chat_read_markers",
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("last_read_message_id", sa.Uuid(), nullable=False),
        sa.Column("last_read_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chat_id"],
            ["chats.id"],
            name=op.f("fk_chat_read_markers_chat_id_chats"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["last_read_message_id"],
            ["chat_messages.id"],
            name=op.f("fk_chat_read_markers_last_read_message_id_chat_messages"),
        ),
        sa.PrimaryKeyConstraint("chat_id", "user_id", name=op.f("pk_chat_read_markers")),
    )


def downgrade() -> None:
    op.drop_table("chat_read_markers")
    op.drop_index("ix_chat_messages_author_created", table_name="chat_messages")
    op.drop_index(
        "ux_chat_messages_author_client",
        table_name="chat_messages",
        postgresql_where=sa.text("client_message_id IS NOT NULL"),
    )
    op.drop_index("ix_chat_messages_chat_created", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index(
        "ix_chats_state_read_only_at",
        table_name="chats",
        postgresql_where=sa.text("state = 'open'"),
    )
    op.drop_table("chats")
