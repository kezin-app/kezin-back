from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base
from app.modules.requests.domain.enums import (
    ReplyOutcome,
    RequestStatus,
    RequestType,
    StatusDetail,
    SubjectKind,
)


def _in(values: type) -> str:
    return ", ".join(f"'{item.value}'" for item in values)  # type: ignore[attr-defined]


class RequestModel(Base):
    """One row per source entity: a join request, a case, a moderation action or an export
    (requests.md §2.1). Written only by the projection."""

    __tablename__ = "requests"
    __table_args__ = (
        CheckConstraint(f"type IN ({_in(RequestType)})", name="type"),
        CheckConstraint(f"status IN ({_in(RequestStatus)})", name="status"),
        CheckConstraint(f"status_detail IN ({_in(StatusDetail)})", name="status_detail"),
        CheckConstraint(f"subject_kind IN ({_in(SubjectKind)})", name="subject_kind"),
        CheckConstraint(f"reply_outcome IN ({_in(ReplyOutcome)})", name="reply_outcome"),
        Index("ix_requests_user_status_created", "user_id", "status", "created_at"),
        Index("ix_requests_completed", "completed_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    status_detail: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_kind: Mapped[str] = mapped_column(String(7), nullable=False)
    subject_event_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    subject_event_title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    case_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    report_target_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    report_category: Mapped[str | None] = mapped_column(String(3), nullable=True)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reply_outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    appeal_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    link_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    join_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decision_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    export_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_aggregate_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RequestTimelineEntryModel(Base):
    """A dated step of a request; unique by the outbox row that wrote it (requests.md §2.2)."""

    __tablename__ = "request_timeline_entries"
    __table_args__ = (
        CheckConstraint(f"status_detail IN ({_in(StatusDetail)})", name="status_detail"),
        Index("ix_request_timeline_entries_request", "request_id", "occurred_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    request_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("requests.id", ondelete="CASCADE"), nullable=False
    )
    status_detail: Mapped[str] = mapped_column(String(20), nullable=False)
    note_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_outbox_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, unique=True)
