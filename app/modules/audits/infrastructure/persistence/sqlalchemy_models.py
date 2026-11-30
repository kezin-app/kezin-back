from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    desc,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

STAFF_ROLES_CHECK = "actor_role IN ('super_admin', 'admin', 'moderator', 'support')"
ACCESS_KINDS_CHECK = (
    "access_kind IN ('profile_view', 'case_view', 'event_view', 'blocks_view', "
    "'invitation_file_view', 'phone_search', 'data_export', 'deletion', 'csv_export', "
    "'access_log_view')"
)
ACTION_FORMAT_CHECK = "action ~ '^[a-z_]+\\.[a-z_]+\\.[a-z_]+$'"


class AuditActionEntryModel(Base):
    """One staff or system action (audits.md §2.1). Append-only and never purged.

    Database triggers (migration 0014) refuse UPDATE, DELETE and TRUNCATE. `seq` is the chain
    order and may have gaps; `entry_hash` chains the rows (D-28). No foreign keys: the actor,
    session, case and object belong to other modules.
    """

    __tablename__ = "audit_action_entries"
    __table_args__ = (
        UniqueConstraint("seq", name="uq_audit_action_entries_seq"),
        CheckConstraint("actor_kind IN ('staff', 'system')", name="actor_kind"),
        CheckConstraint(STAFF_ROLES_CHECK, name="actor_role"),
        CheckConstraint(ACTION_FORMAT_CHECK, name="action"),
        CheckConstraint("char_length(reason) <= 2000", name="reason"),
        Index("ix_audit_action_entries_occurred_at", desc("occurred_at")),
        Index("ix_audit_action_entries_actor", "actor_id", desc("occurred_at")),
        Index("ix_audit_action_entries_object", "object_type", "object_id", desc("occurred_at")),
        Index("ix_audit_action_entries_case", "case_id"),
        Index(
            "ix_audit_action_entries_emergency",
            "is_emergency",
            postgresql_where=text("is_emergency"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(6), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    is_emergency: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    module: Mapped[str] = mapped_column(String(32), nullable=False)
    object_type: Mapped[str] = mapped_column(String(40), nullable=False)
    object_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    rule_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    authority_order_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    entry_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)


class AuditAccessEntryModel(Base):
    """One staff look at personal data (audits.md §2.2). Append-only, purged after 12 months.

    A database trigger (migration 0014) refuses UPDATE; DELETE and TRUNCATE are refused unless
    the purge job's transaction sets `kezin.audit_purge` to `on`.
    """

    __tablename__ = "audit_access_entries"
    __table_args__ = (
        CheckConstraint(STAFF_ROLES_CHECK, name="actor_role"),
        CheckConstraint(ACCESS_KINDS_CHECK, name="access_kind"),
        Index("ix_audit_access_entries_actor", "actor_id", desc("occurred_at")),
        Index("ix_audit_access_entries_object", "object_type", "object_id", desc("occurred_at")),
        Index("ix_audit_access_entries_purge_after", "purge_after"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(16), nullable=False)
    is_emergency: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    access_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    object_type: Mapped[str] = mapped_column(String(40), nullable=False)
    object_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    purge_after: Mapped[date] = mapped_column(Date, nullable=False)
