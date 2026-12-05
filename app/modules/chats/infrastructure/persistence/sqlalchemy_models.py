from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base


class ChatModel(Base):
    """The chat of one event (chats.md §2 `chats`; BRQ-09 R1).

    `event_id` and `organizer_id` are plain references to events and users: no foreign key
    crosses a module.
    """

    __tablename__ = "chats"
    __table_args__ = (
        CheckConstraint("state IN ('open', 'read_only', 'deleted')", name="state"),
        Index(
            "ix_chats_state_read_only_at",
            "state",
            "read_only_at",
            postgresql_where=sql_text("state = 'open'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, unique=True)
    organizer_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="open")
    event_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_only_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    frozen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_only_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )


class ChatMessageModel(Base):
    """One message of a chat (chats.md §2 `chat_messages`; BRQ-09 4.7).

    `created_at` is strictly increasing per chat (Decision D-19): the writer takes the per-chat
    lock and stores `max(now, previous + 1 µs)`. The text of a removed message stays in the row.
    """

    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("kind IN ('user', 'system')", name="kind"),
        CheckConstraint(
            "status IN ('sent', 'hidden_pending_review', 'removed_by_moderator')", name="status"
        ),
        CheckConstraint(
            "system_event IS NULL OR system_event IN ('event_cancelled')", name="event"
        ),
        CheckConstraint(
            "(kind = 'user' AND author_id IS NOT NULL AND text IS NOT NULL"
            " AND char_length(btrim(text)) BETWEEN 1 AND 2000 AND system_event IS NULL)"
            " OR (kind = 'system' AND author_id IS NULL AND text IS NULL"
            " AND system_event IS NOT NULL)",
            name="shape",
        ),
        Index("ix_chat_messages_chat_created", "chat_id", sql_text("created_at DESC")),
        Index(
            "ux_chat_messages_author_client",
            "author_id",
            "client_message_id",
            unique=True,
            postgresql_where=sql_text("client_message_id IS NOT NULL"),
        ),
        Index("ix_chat_messages_author_created", "author_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    chat_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("chats.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    author_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    system_event: Mapped[str | None] = mapped_column(String(32))
    text: Mapped[str | None] = mapped_column(Text)
    contains_link: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sql_text("false")
    )
    client_message_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="sent")
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    moderation_case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_by_staff_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class ChatReadMarkerModel(Base):
    """The last message a member has read (chats.md §2 `chat_read_markers`; BRQ-09 R8).

    `user_id` is a plain reference to users. The marker only moves forward.
    """

    __tablename__ = "chat_read_markers"

    chat_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    last_read_message_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("chat_messages.id"), nullable=False
    )
    last_read_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )
