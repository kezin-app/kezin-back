from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base


def _timestamp(*, nullable: bool = False) -> Mapped[datetime]:
    if nullable:
        return mapped_column(DateTime(timezone=True), nullable=True)
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class PrivateLinkModel(Base):
    """One private link of a Private Event; the token is derived, never stored (§2)."""

    __tablename__ = "private_links"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'revoked', 'expired', 'replaced')", name="status"),
        CheckConstraint(
            "expired_reason IN ('expires_at', 'max_uses', 'event_started', 'event_cancelled')",
            name="expired_reason",
        ),
        CheckConstraint("max_uses IS NULL OR max_uses >= 1", name="max_uses"),
        CheckConstraint("max_uses IS NULL OR uses_count <= max_uses", name="uses_count"),
        Index(
            "uq_private_links_event_active",
            "event_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="active", server_default="active"
    )
    expires_at: Mapped[datetime | None] = _timestamp(nullable=True)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uses_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = _timestamp()
    ended_at: Mapped[datetime | None] = _timestamp(nullable=True)
    expired_reason: Mapped[str | None] = mapped_column(String(15), nullable=True)
    replaced_by_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("private_links.id"), nullable=True
    )


class PrivateLinkRedemptionModel(Base):
    """A signed-in user opened the link: the join right, not a use (§2)."""

    __tablename__ = "private_link_redemptions"
    __table_args__ = (Index("ix_private_link_redemptions_user_event", "user_id", "event_id"),)

    private_link_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("private_links.id"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    redeemed_at: Mapped[datetime] = _timestamp()
    join_counted_at: Mapped[datetime | None] = _timestamp(nullable=True)


class InvitationModel(Base):
    """An in-app invitation; `status` and `delivered` are never shown to the sender (§2)."""

    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint("status IN ('sent', 'accepted', 'declined', 'reported')", name="status"),
        UniqueConstraint("event_id", "sender_id", "recipient_id"),
        Index("ix_invitations_sender_local_date", "sender_id", "sender_local_date"),
        Index(
            "ix_invitations_recipient_delivered",
            "recipient_id",
            "status",
            postgresql_where=text("delivered"),
        ),
        Index(
            "ix_invitations_sender_reported",
            "sender_id",
            "status",
            "decided_at",
            postgresql_where=text("status = 'reported'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sender_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    recipient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="sent", server_default="sent"
    )
    delivered: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    sender_local_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = _timestamp()
    decided_at: Mapped[datetime | None] = _timestamp(nullable=True)
    report_case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class InvitationCooldownModel(Base):
    """The projection of a reports cooldown decision (AD-17); invitations never ends one."""

    __tablename__ = "invitation_cooldowns"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'ended')", name="status"),
        CheckConstraint("source IN ('automated', 'moderator')", name="source"),
        UniqueConstraint("decision_id"),
        Index("ix_invitation_cooldowns_user_status", "user_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="active", server_default="active"
    )
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    applied_at: Mapped[datetime] = _timestamp()
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = _timestamp(nullable=True)
    lift_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
