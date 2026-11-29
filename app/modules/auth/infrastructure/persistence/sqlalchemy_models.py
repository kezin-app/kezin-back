from __future__ import annotations

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AuthIdentityModel(Base):
    """A verified phone or provider identity of an account (auth.md §2.1).

    `user_id` points at users without a foreign key (AD-1).
    """

    __tablename__ = "auth_identities"
    __table_args__ = (
        CheckConstraint("provider IN ('phone', 'apple', 'google')", name="provider"),
        UniqueConstraint("provider", "subject", name="uq_auth_identities_provider_subject"),
        UniqueConstraint("user_id", "provider", name="uq_auth_identities_user_provider"),
        Index("ix_auth_identities_user", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(String(8), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuthSessionModel(Base):
    """An app or staff session; `id` is the JWT claim `sid` (auth.md §2.2).

    `user_id` points at users without a foreign key (AD-1).
    """

    __tablename__ = "auth_sessions"
    __table_args__ = (
        CheckConstraint("kind IN ('app', 'staff')", name="kind"),
        CheckConstraint("platform IN ('ios', 'android', 'web')", name="platform"),
        CheckConstraint("scope IN ('full', 'account_restricted')", name="scope"),
        CheckConstraint(
            "revoke_reason IN ('sign_out', 'revoked_by_user', 'expired', 'account_status', "
            "'account_linked', 'token_reuse', 'idle_timeout')",
            name="revoke_reason",
        ),
        UniqueConstraint("refresh_token_hash", name="uq_auth_sessions_refresh_hash"),
        Index(
            "ix_auth_sessions_user_active",
            "user_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_auth_sessions_expires", "expires_at"),
        Index(
            "ix_auth_sessions_revoked",
            "revoked_at",
            postgresql_where=text("revoked_at IS NOT NULL"),
        ),
        Index(
            "ix_auth_sessions_previous_refresh_hash",
            "previous_refresh_token_hash",
            postgresql_where=text("previous_refresh_token_hash IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(5), nullable=False)
    platform: Mapped[str] = mapped_column(String(8), nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    device_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    refresh_token_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    previous_refresh_token_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    revoked_by_session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class AuthStaffCredentialModel(Base):
    """E-mail and password credentials of a staff account (auth.md §2.3).

    `user_id` points at users without a foreign key (AD-1); the account has a staff role. The
    password hash and the setup token hash are never logged.
    """

    __tablename__ = "auth_staff_credentials"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lower"),
        UniqueConstraint("email", name="uq_auth_staff_credentials_email"),
        Index(
            "ix_auth_staff_credentials_setup_token",
            "setup_token_hash",
            postgresql_where=text("setup_token_hash IS NOT NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    setup_token_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    setup_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failed_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_emergency: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserActivityDayModel(Base):
    """One row per app user and Asia/Almaty day with activity (auth.md §2.4; BRQ-13 S4).

    `user_id` points at users without a foreign key (AD-1). Read only as counts; purged after
    35 days.
    """

    __tablename__ = "auth_user_activity_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    is_kz: Mapped[bool] = mapped_column(Boolean, nullable=False)
