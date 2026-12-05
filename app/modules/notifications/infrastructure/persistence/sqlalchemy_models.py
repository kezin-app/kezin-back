from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base

_NIL_UUID = "'00000000-0000-0000-0000-000000000000'::uuid"
_OPTIONAL_TYPES = (
    "'join_request_received', 'join_request_decided', 'reminder_24h', 'reminder_2h', "
    "'chat_message', 'event_invitation', 'check_off_reminder'"
)
_DELIVERY_STATUSES = "'pending', 'held', 'sending', 'delivered', 'not_delivered', 'dropped'"
_NOT_DELIVERED_REASONS = "'no_token', 'permission_off', 'retries_exhausted', 'invalid_token'"
_ATTEMPT_STATUSES = "'pending', 'sent', 'failed', 'abandoned'"
_LANGUAGES = "'ru', 'kk', 'en'"


def _created_at() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


def _updated_at() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )


class NotificationModel(Base):
    """One center item (`notifications.md` §2 `notifications`). Texts are not stored: they are
    rendered from `type`, `variant` and `params`. `user_id`, `event_id` and the `target_*` ids
    belong to other modules: no foreign key."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(f"delivery_status IN ({_DELIVERY_STATUSES})", name="delivery_status"),
        CheckConstraint(
            f"not_delivered_reason IS NULL OR not_delivered_reason IN ({_NOT_DELIVERED_REASONS})",
            name="not_delivered_reason",
        ),
        UniqueConstraint("source_outbox_id", "user_id", name="ux_notifications_source"),
        Index("ix_notifications_user_created", "user_id", text("created_at DESC")),
        Index(
            "ix_notifications_user_unread",
            "user_id",
            postgresql_where=text("read_at IS NULL AND counts_in_badge"),
        ),
        Index("ix_notifications_merge", "user_id", "merge_key", "merge_window_ends_at"),
        Index(
            "ix_notifications_held",
            "held_until",
            postgresql_where=text("delivery_status = 'held'"),
        ),
        Index(
            "ix_notifications_marketing",
            "user_id",
            "created_at",
            postgresql_where=text("type LIKE 'marketing_%'"),
        ),
        Index("ix_notifications_expires", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    variant: Mapped[str | None] = mapped_column(String(32))
    params: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    event_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    event_title: Mapped[str | None] = mapped_column(String(80))
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_event_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    target_chat_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    target_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    target_decision_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_outbox_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    merge_key: Mapped[str | None] = mapped_column(String(64))
    merge_window_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    counts_in_badge: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    delivery_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    not_delivered_reason: Mapped[str | None] = mapped_column(String(32))
    held_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NotificationPushTokenModel(Base):
    """The FCM token of one app session (`notification_push_tokens`): AES-GCM ciphertext to send
    with, SHA-256 hash to look up and to move the token between users."""

    __tablename__ = "notification_push_tokens"
    __table_args__ = (
        CheckConstraint("platform IN ('ios', 'android')", name="platform"),
        CheckConstraint(f"language IN ({_LANGUAGES})", name="language"),
        CheckConstraint("permission IN ('granted', 'denied', 'provisional')", name="permission"),
        UniqueConstraint("session_id", name="ux_notification_push_tokens_session"),
        UniqueConstraint("token_hash", name="ux_notification_push_tokens_hash"),
        Index("ix_notification_push_tokens_user", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    platform: Mapped[str] = mapped_column(String(8), nullable=False)
    token_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    permission: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class NotificationDeliveryModel(Base):
    """One push attempt chain of one notification to one device (`notification_deliveries`)."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        CheckConstraint(f"status IN ({_ATTEMPT_STATUSES})", name="status"),
        CheckConstraint("attempt_count BETWEEN 0 AND 4", name="attempt_count"),
        Index("ix_notification_deliveries_notification", "notification_id"),
        Index("ix_notification_deliveries_token", "push_token_id"),
        Index(
            "ix_notification_deliveries_retry",
            "next_attempt_at",
            postgresql_where=text("status = 'failed'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    notification_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    push_token_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("notification_push_tokens.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    attempt_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()


class NotificationSettingModel(Base):
    """A switch the user changed (`notification_settings`); a missing row means on (R2)."""

    __tablename__ = "notification_settings"
    __table_args__ = (CheckConstraint(f"type IN ({_OPTIONAL_TYPES})", name="type"),)

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    type: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = _updated_at()


class NotificationStaffAlertModel(Base):
    """A staff alert for the Web Admin (`notification_staff_alerts`, admin-surface CR 17).
    Holds ids and counts only, never personal data."""

    __tablename__ = "notification_staff_alerts"
    __table_args__ = (
        Index("ix_notification_staff_alerts_created", text("created_at DESC")),
        Index("ix_notification_staff_alerts_recipient", "recipient_user_id"),
        # StaffAlertService idempotency: the same alert for the same object (and threshold) and
        # recipient is stored once.
        Index(
            "ux_notification_staff_alerts_idempotency",
            "alert_type",
            "object_id",
            text(f"COALESCE(recipient_user_id, {_NIL_UUID})"),
            text("COALESCE(params ->> 'threshold', '')"),
            unique=True,
            postgresql_where=text("object_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    alert_type: Mapped[str] = mapped_column(String(40), nullable=False)
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(16)), nullable=False)
    recipient_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    object_type: Mapped[str | None] = mapped_column(String(32))
    object_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    params: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()


class NotificationStaffAlertReadModel(Base):
    """Read state of one alert per staff member (`notification_staff_alert_reads`)."""

    __tablename__ = "notification_staff_alert_reads"

    alert_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("notification_staff_alerts.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class NotificationStaffPushTokenModel(Base):
    """The FCM web-push token of one staff browser (`notification_staff_push_tokens`, D-35)."""

    __tablename__ = "notification_staff_push_tokens"
    __table_args__ = (
        CheckConstraint(f"language IN ({_LANGUAGES})", name="language"),
        UniqueConstraint("session_id", name="ux_notification_staff_push_tokens_session"),
        UniqueConstraint("token_hash", name="ux_notification_staff_push_tokens_hash"),
        Index("ix_notification_staff_push_tokens_user", "user_id"),
        Index("ix_notification_staff_push_tokens_updated", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    token_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class NotificationCheckOffScheduleModel(Base):
    """The N15 check-off schedule of one event (`notification_check_off_schedules`)."""

    __tablename__ = "notification_check_off_schedules"
    __table_args__ = (
        CheckConstraint("status IN ('scheduled', 'sent', 'skipped', 'cancelled')", name="status"),
        Index(
            "ix_notification_check_off_due",
            "fire_at",
            postgresql_where=text("status = 'scheduled'"),
        ),
    )

    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    organizer_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fire_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="scheduled", server_default="scheduled"
    )
    notification_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("notifications.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = _updated_at()
