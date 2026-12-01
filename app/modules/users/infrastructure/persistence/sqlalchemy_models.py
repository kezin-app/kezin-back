from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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
from app.modules.users.domain.enums import UserRole, UserStatus

APP_PROFILE_CHECK = (
    "role <> 'user' OR status = 'deleted' OR "
    "(display_name IS NOT NULL AND date_of_birth IS NOT NULL AND city_id IS NOT NULL)"
)


class UserModel(Base):
    """The account and profile of a person, app user or staff (users.md §2.1).

    `status`, `status_until`, `status_reason_code` and `status_case_id` are derived from
    `user_account_holds` (AD-10). `ck_users_app_profile` was added `NOT VALID` by
    migration 0010 and validated by the retirement migration; it checks every insert and update.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'support', 'moderator', 'admin', 'super_admin')", name="role"
        ),
        CheckConstraint(
            "status IN ('active', 'suspended', 'banned', 'deletion_requested', 'deleted')",
            name="status",
        ),
        CheckConstraint("gender IN ('female', 'male')", name="gender"),
        CheckConstraint(
            "spoken_languages <@ ARRAY['ru', 'kk', 'en', 'other']::varchar[]",
            name="spoken_languages",
        ),
        CheckConstraint(
            "interface_language IN ('system', 'ru', 'kk', 'en')", name="interface_language"
        ),
        CheckConstraint("effective_language IN ('ru', 'kk', 'en')", name="effective_language"),
        CheckConstraint("feed_mode IN ('personalized', 'non_personalized')", name="feed_mode"),
        CheckConstraint("commercial_set_by IN ('user', 'moderator')", name="commercial_set_by"),
        CheckConstraint(APP_PROFILE_CHECK, name="app_profile"),
        Index("ix_users_role", "role", postgresql_where=text("role <> 'user'")),
        Index(
            "ix_users_deletion_due",
            "deletion_due_on",
            postgresql_where=text("status = 'deletion_requested'"),
        ),
        Index(
            "ix_users_display_name_trgm",
            "display_name",
            postgresql_using="gin",
            postgresql_ops={"display_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    role: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=UserRole.USER.value,
        server_default=UserRole.USER.value,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=UserStatus.ACTIVE.value,
        server_default=UserStatus.ACTIVE.value,
        index=True,
    )
    status_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status_reason_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status_case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    authorization_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    display_name: Mapped[str | None] = mapped_column(String(40), nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    gender: Mapped[str | None] = mapped_column(String(6), nullable=True)
    city_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    interest_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), nullable=False, server_default=text("'{}'")
    )
    spoken_languages: Mapped[list[str]] = mapped_column(
        ARRAY(String(5)), nullable=False, server_default=text("'{}'")
    )
    interface_language: Mapped[str] = mapped_column(
        String(6), nullable=False, server_default="system"
    )
    effective_language: Mapped[str] = mapped_column(String(2), nullable=False, default="ru")
    feed_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="personalized"
    )
    avatar_media_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    cover_media_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    is_commercial: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    commercial_set_by: Mapped[str | None] = mapped_column(String(9), nullable=True)
    commercial_set_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deletion_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deletion_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class UserAccountHoldModel(Base):
    """A fact that restricts the account; the source of the derived status (users.md §2.1a).

    `source_ref` is unique per kind, except for `merge`: several provisional accounts may merge
    into one account, and each account has at most one `merge` hold (story 3-2 amendment).
    """

    __tablename__ = "user_account_holds"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('suspension', 'ban', 'deletion', 'age_check', 'merge')", name="kind"
        ),
        CheckConstraint(
            "source IN ('reports_action', 'user', 'staff', 'c1_withdrawal', 'age_check', 'merge')",
            name="source",
        ),
        CheckConstraint(
            "release_cause IN ('moderation_reverted', 'moderation_ended')", name="release_cause"
        ),
        Index("ix_account_holds_active", "user_id", postgresql_where=text("released_at IS NULL")),
        Index(
            "uq_user_account_holds_kind_source_ref",
            "kind",
            "source_ref",
            unique=True,
            postgresql_where=text("source_ref IS NOT NULL AND kind <> 'merge'"),
        ),
        Index(
            "uq_user_account_holds_merge_user",
            "user_id",
            unique=True,
            postgresql_where=text("kind = 'merge'"),
        ),
    )

    hold_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    source_ref: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    release_cause: Mapped[str | None] = mapped_column(String(20), nullable=True)


class UserConsentRecordModel(Base):
    """An append-only consent record (users.md §2.2)."""

    __tablename__ = "user_consent_records"
    __table_args__ = (
        CheckConstraint("consent_type IN ('c1', 'c2', 'c5')", name="consent_type"),
        CheckConstraint(
            "method IN ('registration', 'settings', 'push_link', 're_consent', 'text_changed', "
            "'deletion')",
            name="method",
        ),
        Index(
            "ix_user_consent_records_current",
            "user_id",
            "consent_type",
            text("recorded_at DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    consent_type: Mapped[str] = mapped_column(String(2), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    documents: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    method: Mapped[str] = mapped_column(String(12), nullable=False)
    reset_notice_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserAcknowledgmentModel(Base):
    """A participant or organizer risk acknowledgment per document set (users.md §2.3)."""

    __tablename__ = "user_acknowledgments"
    __table_args__ = (
        CheckConstraint("type IN ('participant', 'organizer')", name="type"),
        UniqueConstraint(
            "user_id", "type", "documents_key", name="uq_user_acknowledgments_version"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(11), nullable=False)
    documents: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    documents_key: Mapped[str] = mapped_column(String(200), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserIdentityFlagModel(Base):
    """A 30-day flag on an identity hash after a refused registration (users.md §2.4)."""

    __tablename__ = "user_identity_flags"
    __table_args__ = (
        CheckConstraint("reason IN ('under_age_registration', 'suspected_minor')", name="reason"),
        Index("ix_user_identity_flags_hash_until", "identity_hash", "flagged_until"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    identity_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(22), nullable=False)
    flagged_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    first_date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserAgeReviewModel(Base):
    """A retried registration with another date of birth, for a moderator (users.md §2.5)."""

    __tablename__ = "user_age_reviews"
    __table_args__ = (CheckConstraint("status IN ('open', 'refused', 'allowed')", name="status"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    flag_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("user_identity_flags.id"), nullable=False
    )
    identity_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    attempted_date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class UserDeletionModel(Base):
    """An account deletion request and its erasure (users.md §2.6)."""

    __tablename__ = "user_deletions"
    __table_args__ = (
        CheckConstraint("source IN ('user', 'staff')", name="source"),
        CheckConstraint(
            "reason IN ('user_request', 'consent_withdrawn', 'data_subject_request', 'under_age')",
            name="reason",
        ),
        CheckConstraint(
            "status IN ('requested', 'sign_in_blocked', 'completed', 'partially_held')",
            name="status",
        ),
        Index(
            "uq_user_deletions_open_user",
            "user_id",
            unique=True,
            postgresql_where=text("status <> 'completed'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(5), nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sign_in_blocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    held_scopes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class UserLegalHoldModel(Base):
    """Data of a user kept under a legal hold (users.md §2.7)."""

    __tablename__ = "user_legal_holds"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    placed_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    scope: Mapped[str] = mapped_column(String(100), nullable=False)
    held_module: Mapped[str] = mapped_column(String(30), nullable=False)
    held_object_type: Mapped[str] = mapped_column(String(30), nullable=False)
    held_object_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), nullable=False, server_default=text("'{}'")
    )


class UserDataExportModel(Base):
    """A personal data export request and its file (users.md §2.8)."""

    __tablename__ = "user_data_exports"
    __table_args__ = (
        CheckConstraint("source IN ('user', 'staff')", name="source"),
        CheckConstraint("status IN ('preparing', 'ready', 'expired')", name="status"),
        Index(
            "ix_user_data_exports_user_requested",
            "user_id",
            text("requested_at DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(5), nullable=False)
    status: Mapped[str] = mapped_column(String(9), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    link_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserDataSubjectRequestModel(Base):
    """A data-subject request received outside the app and run by staff (users.md §2.9).
    `failed_attempts` counts wrong verification codes; the fifth one rejects the request."""

    __tablename__ = "user_data_subject_requests"
    __table_args__ = (
        CheckConstraint("kind IN ('export', 'deletion')", name="kind"),
        CheckConstraint(
            "status IN ('awaiting_verification', 'verified', 'executed', 'rejected')",
            name="status",
        ),
        CheckConstraint(
            "received_via IN ('email', 'letter', 'phone_call', 'other')", name="received_via"
        ),
        Index(
            "uq_user_data_subject_requests_open",
            "user_id",
            "kind",
            unique=True,
            postgresql_where=text("status IN ('awaiting_verification', 'verified')"),
        ),
        Index(
            "ix_user_data_subject_requests_user_created",
            "user_id",
            text("created_at DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    received_via: Mapped[str] = mapped_column(String(16), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    challenge_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    verification_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verification_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    export_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("user_data_exports.id"), nullable=True
    )
    deletion_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("user_deletions.id"), nullable=True
    )
    failed_attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
