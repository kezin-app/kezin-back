"""notifications schema

The eight notifications tables (notifications.md §2): `notifications`, `notification_push_tokens`,
`notification_deliveries`, `notification_settings`, `notification_staff_alerts`,
`notification_staff_alert_reads`, `notification_staff_push_tokens` and
`notification_check_off_schedules`. Enums are CHECK constraints created valid on the empty
tables. Foreign keys stay inside the module (deliveries, alert reads, the check-off schedule's
notification); every user, session, event and chat id belongs to another module and has none.
`ux_notification_staff_alerts_idempotency` makes `StaffAlertService.send` idempotent per alert
type, object, recipient and threshold.

The downgrade drops the eight tables.

Revision ID: 0035_notifications_schema
Revises: 0034_attendances_schema
Create Date: 2026-12-02 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0035_notifications_schema"
down_revision: str | Sequence[str] | None = "0034_attendances_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NIL_UUID = "'00000000-0000-0000-0000-000000000000'::uuid"
OPTIONAL_TYPES = (
    "'join_request_received', 'join_request_decided', 'reminder_24h', 'reminder_2h', "
    "'chat_message', 'event_invitation', 'check_off_reminder'"
)
DELIVERY_STATUSES = "'pending', 'held', 'sending', 'delivered', 'not_delivered', 'dropped'"
NOT_DELIVERED_REASONS = "'no_token', 'permission_off', 'retries_exhausted', 'invalid_token'"
ATTEMPT_STATUSES = "'pending', 'sent', 'failed', 'abandoned'"
LANGUAGES = "'ru', 'kk', 'en'"


def _now() -> sa.TextClause:
    return sa.text("now()")


def _timestamp(name: str, *, nullable: bool = True, now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=_now() if now else None,
    )


def upgrade() -> None:
    _create_notifications()
    _create_push_tokens()
    _create_deliveries()
    _create_settings()
    _create_staff_alerts()
    _create_staff_alert_reads()
    _create_staff_push_tokens()
    _create_check_off_schedules()


def downgrade() -> None:
    op.drop_table("notification_check_off_schedules")
    op.drop_table("notification_staff_push_tokens")
    op.drop_table("notification_staff_alert_reads")
    op.drop_table("notification_staff_alerts")
    op.drop_table("notification_settings")
    op.drop_table("notification_deliveries")
    op.drop_table("notification_push_tokens")
    op.drop_table("notifications")


def _create_notifications() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("variant", sa.String(32), nullable=True),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("event_title", sa.String(80), nullable=True),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_event_id", sa.Uuid(), nullable=True),
        sa.Column("target_chat_id", sa.Uuid(), nullable=True),
        sa.Column("target_request_id", sa.Uuid(), nullable=True),
        sa.Column("target_decision_id", sa.Uuid(), nullable=True),
        sa.Column("source_outbox_id", sa.Uuid(), nullable=False),
        sa.Column("merge_key", sa.String(64), nullable=True),
        _timestamp("merge_window_ends_at"),
        sa.Column("counts_in_badge", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("delivery_status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("not_delivered_reason", sa.String(32), nullable=True),
        _timestamp("held_until"),
        _timestamp("delivered_at"),
        _timestamp("read_at"),
        _timestamp("created_at", nullable=False, now=True),
        _timestamp("updated_at", nullable=False, now=True),
        _timestamp("expires_at", nullable=False),
        sa.CheckConstraint(
            f"delivery_status IN ({DELIVERY_STATUSES})",
            name=op.f("ck_notifications_delivery_status"),
        ),
        sa.CheckConstraint(
            f"not_delivered_reason IS NULL OR not_delivered_reason IN ({NOT_DELIVERED_REASONS})",
            name=op.f("ck_notifications_not_delivered_reason"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
        sa.UniqueConstraint("source_outbox_id", "user_id", name="ux_notifications_source"),
    )
    op.create_index(
        "ix_notifications_user_created",
        "notifications",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_notifications_user_unread",
        "notifications",
        ["user_id"],
        postgresql_where=sa.text("read_at IS NULL AND counts_in_badge"),
    )
    op.create_index(
        "ix_notifications_merge",
        "notifications",
        ["user_id", "merge_key", "merge_window_ends_at"],
    )
    op.create_index(
        "ix_notifications_held",
        "notifications",
        ["held_until"],
        postgresql_where=sa.text("delivery_status = 'held'"),
    )
    op.create_index(
        "ix_notifications_marketing",
        "notifications",
        ["user_id", "created_at"],
        postgresql_where=sa.text("type LIKE 'marketing_%'"),
    )
    op.create_index("ix_notifications_expires", "notifications", ["expires_at"])


def _create_push_tokens() -> None:
    op.create_table(
        "notification_push_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(8), nullable=False),
        sa.Column("token_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("language", sa.String(2), nullable=False),
        sa.Column("permission", sa.String(16), nullable=False),
        _timestamp("created_at", nullable=False, now=True),
        _timestamp("updated_at", nullable=False, now=True),
        sa.CheckConstraint(
            "platform IN ('ios', 'android')",
            name=op.f("ck_notification_push_tokens_platform"),
        ),
        sa.CheckConstraint(
            f"language IN ({LANGUAGES})", name=op.f("ck_notification_push_tokens_language")
        ),
        sa.CheckConstraint(
            "permission IN ('granted', 'denied', 'provisional')",
            name=op.f("ck_notification_push_tokens_permission"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_push_tokens")),
        sa.UniqueConstraint("session_id", name="ux_notification_push_tokens_session"),
        sa.UniqueConstraint("token_hash", name="ux_notification_push_tokens_hash"),
    )
    op.create_index("ix_notification_push_tokens_user", "notification_push_tokens", ["user_id"])


def _create_deliveries() -> None:
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("notification_id", sa.Uuid(), nullable=False),
        sa.Column("push_token_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("attempt_count", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        _timestamp("next_attempt_at"),
        sa.Column("last_error_code", sa.String(64), nullable=True),
        _timestamp("sent_at"),
        _timestamp("created_at", nullable=False, now=True),
        sa.CheckConstraint(
            f"status IN ({ATTEMPT_STATUSES})", name=op.f("ck_notification_deliveries_status")
        ),
        sa.CheckConstraint(
            "attempt_count BETWEEN 0 AND 4", name=op.f("ck_notification_deliveries_attempt_count")
        ),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.id"],
            name=op.f("fk_notification_deliveries_notification_id_notifications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["push_token_id"],
            ["notification_push_tokens.id"],
            name=op.f("fk_notification_deliveries_push_token_id_notification_push_tokens"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
    )
    op.create_index(
        "ix_notification_deliveries_notification", "notification_deliveries", ["notification_id"]
    )
    op.create_index(
        "ix_notification_deliveries_token", "notification_deliveries", ["push_token_id"]
    )
    op.create_index(
        "ix_notification_deliveries_retry",
        "notification_deliveries",
        ["next_attempt_at"],
        postgresql_where=sa.text("status = 'failed'"),
    )


def _create_settings() -> None:
    op.create_table(
        "notification_settings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        _timestamp("updated_at", nullable=False, now=True),
        sa.CheckConstraint(
            f"type IN ({OPTIONAL_TYPES})", name=op.f("ck_notification_settings_type")
        ),
        sa.PrimaryKeyConstraint("user_id", "type", name=op.f("pk_notification_settings")),
    )


def _create_staff_alerts() -> None:
    op.create_table(
        "notification_staff_alerts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("alert_type", sa.String(40), nullable=False),
        sa.Column("roles", postgresql.ARRAY(sa.String(16)), nullable=False),
        sa.Column("recipient_user_id", sa.Uuid(), nullable=True),
        sa.Column("object_type", sa.String(32), nullable=True),
        sa.Column("object_id", sa.Uuid(), nullable=True),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        _timestamp("email_sent_at"),
        _timestamp("created_at", nullable=False, now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_staff_alerts")),
    )
    op.create_index(
        "ix_notification_staff_alerts_created",
        "notification_staff_alerts",
        [sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_notification_staff_alerts_recipient", "notification_staff_alerts", ["recipient_user_id"]
    )
    op.create_index(
        "ux_notification_staff_alerts_idempotency",
        "notification_staff_alerts",
        [
            "alert_type",
            "object_id",
            sa.text(f"COALESCE(recipient_user_id, {NIL_UUID})"),
            sa.text("COALESCE(params ->> 'threshold', '')"),
        ],
        unique=True,
        postgresql_where=sa.text("object_id IS NOT NULL"),
    )


def _create_staff_alert_reads() -> None:
    op.create_table(
        "notification_staff_alert_reads",
        sa.Column("alert_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        _timestamp("read_at", nullable=False, now=True),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["notification_staff_alerts.id"],
            name=op.f("fk_notification_staff_alert_reads_alert_id_notification_staff_alerts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "alert_id", "user_id", name=op.f("pk_notification_staff_alert_reads")
        ),
    )


def _create_staff_push_tokens() -> None:
    op.create_table(
        "notification_staff_push_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("token_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("language", sa.String(2), nullable=False),
        _timestamp("created_at", nullable=False, now=True),
        _timestamp("updated_at", nullable=False, now=True),
        sa.CheckConstraint(
            f"language IN ({LANGUAGES})", name=op.f("ck_notification_staff_push_tokens_language")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_staff_push_tokens")),
        sa.UniqueConstraint("session_id", name="ux_notification_staff_push_tokens_session"),
        sa.UniqueConstraint("token_hash", name="ux_notification_staff_push_tokens_hash"),
    )
    op.create_index(
        "ix_notification_staff_push_tokens_user", "notification_staff_push_tokens", ["user_id"]
    )
    op.create_index(
        "ix_notification_staff_push_tokens_updated",
        "notification_staff_push_tokens",
        ["updated_at"],
    )


def _create_check_off_schedules() -> None:
    op.create_table(
        "notification_check_off_schedules",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("organizer_id", sa.Uuid(), nullable=False),
        _timestamp("fire_at", nullable=False),
        sa.Column("status", sa.String(16), server_default="scheduled", nullable=False),
        sa.Column("notification_id", sa.Uuid(), nullable=True),
        _timestamp("updated_at", nullable=False, now=True),
        sa.CheckConstraint(
            "status IN ('scheduled', 'sent', 'skipped', 'cancelled')",
            name=op.f("ck_notification_check_off_schedules_status"),
        ),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.id"],
            name=op.f("fk_notification_check_off_schedules_notification_id_notifications"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_notification_check_off_schedules")),
    )
    op.create_index(
        "ix_notification_check_off_due",
        "notification_check_off_schedules",
        ["fire_at"],
        postgresql_where=sa.text("status = 'scheduled'"),
    )
