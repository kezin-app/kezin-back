from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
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
_CATEGORIES = ", ".join(f"'r{number}'" for number in range(1, 18))
_TARGET_TYPES = (
    "'event', 'user', 'avatar', 'cover_photo', 'message', 'invitation', 'platform', 'photo'"
)
_ACTION_TARGET_TYPES = "'event', 'user', 'avatar', 'cover_photo', 'message', 'photo', 'invitation'"
_SEVERITIES = "'s1', 's2', 's3', 's4'"
_STATUSES = "'received', 'triaged', 'decided', 'answered', 'appealed', 'closed'"
_NO_RULE_ACTIONS = "'approve_event', 'restore'"


def _created_at() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


def _uuid_pk() -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)


class ReportReplyTemplateModel(Base):
    """Localized, versioned reply templates served to staff (reports.md §2.13)."""

    __tablename__ = "report_reply_template"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('report_reply', 'appeal_decision', 'invitation_file', 'guest_reply')",
            name="purpose",
        ),
        UniqueConstraint("code", "version"),
    )

    id: Mapped[UUID] = _uuid_pk()
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    texts: Mapped[dict[str, dict[str, str]]] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = _created_at()


class ReportTargetSnapshotModel(Base):
    """The target as it was at submission (reports.md §2.4)."""

    __tablename__ = "report_target_snapshot"
    __table_args__ = (CheckConstraint(f"target_type IN ({_TARGET_TYPES})", name="target_type"),)

    id: Mapped[UUID] = _uuid_pk()
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    owner_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    media_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), nullable=False, default=list, server_default=text("'{}'")
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class ReportCaseGroupModel(Base):
    """Cases about one target, or one-tap invitation reports per sender (reports.md §2.3)."""

    __tablename__ = "report_case_group"
    __table_args__ = (
        CheckConstraint("kind IN ('target', 'invitation_sender')", name="kind"),
        CheckConstraint(f"target_type IN ({_TARGET_TYPES})", name="target_type"),
        CheckConstraint("status IN ('open', 'decided', 'replied', 'closed')", name="status"),
        CheckConstraint(
            "decision IN ('no_violation', 'warning', 'invitation_cooldown', 'other_action')",
            name="decision",
        ),
        CheckConstraint(
            "kind <> 'target' OR (target_type IS NOT NULL AND target_id IS NOT NULL)",
            name="target_kind_target",
        ),
        Index(
            "uq_report_case_group_invitation_sender_open",
            "subject_user_id",
            unique=True,
            postgresql_where=text("kind = 'invitation_sender' AND status = 'open'"),
        ),
        Index(
            "uq_report_case_group_target_open",
            "target_type",
            "target_id",
            unique=True,
            postgresql_where=text("kind = 'target' AND status = 'open'"),
        ),
    )

    id: Mapped[UUID] = _uuid_pk()
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    target_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    subject_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="open", server_default="open"
    )
    decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    nearest_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ReportCaseCounterModel(Base):
    """One counter row per Asia/Almaty year (reports.md §2.6)."""

    __tablename__ = "report_case_counter"
    __table_args__ = (CheckConstraint("last_value BETWEEN 0 AND 999999", name="last_value"),)

    year: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False)


class AutomatedDecisionModel(Base):
    """One automated measure against a user or an event (reports.md §2.8)."""

    __tablename__ = "automated_decision"
    __table_args__ = (
        CheckConstraint(
            "decision_type IN ('approval_only_joining', 'invitation_cooldown', 'event_auto_hide')",
            name="decision_type",
        ),
        CheckConstraint(
            "source_module IN ('participations', 'reports', 'events')", name="source_module"
        ),
        CheckConstraint("status IN ('applied', 'lifted')", name="status"),
        CheckConstraint("unit IN ('percent', 'count')", name="unit"),
        CheckConstraint(
            "metric_name IN ('attendance_last_10_confirmed', 'invitation_spam_reports_30d', "
            "'stop_word_match')",
            name="metric_name",
        ),
        CheckConstraint(
            "lift_reason IN ('appeal_upheld', 'moderator_lifted', 'metric_recovered', 'expired')",
            name="lift_reason",
        ),
        Index(
            "uq_automated_decision_user_applied",
            "user_id",
            "decision_type",
            unique=True,
            postgresql_where=text("status = 'applied' AND decision_type <> 'event_auto_hide'"),
        ),
        Index(
            "uq_automated_decision_event_applied",
            "subject_id",
            unique=True,
            postgresql_where=text("decision_type = 'event_auto_hide' AND status = 'applied'"),
        ),
        Index(
            "ix_automated_decision_ends",
            "ends_at",
            postgresql_where=text("status = 'applied' AND ends_at IS NOT NULL"),
        ),
        Index("ix_automated_decision_user", "user_id", text("created_at DESC")),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_module: Mapped[str] = mapped_column(String(20), nullable=False)
    source_outbox_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    subject_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    subject_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    subject_snapshot_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_target_snapshot.id"), nullable=True
    )
    metric_name: Mapped[str] = mapped_column(String(40), nullable=False)
    metric_value: Mapped[int] = mapped_column(Integer, nullable=False)
    metric_numerator: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metric_denominator: Mapped[int | None] = mapped_column(Integer, nullable=True)
    threshold: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(
        String(8), nullable=False, default="applied", server_default="applied"
    )
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lift_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = _created_at()


class ReportCaseModel(Base):
    """One reporter's report, appeal, guest complaint or event-review item (reports.md §2.1)."""

    __tablename__ = "report_case"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('report', 'appeal', 'guest_complaint', 'event_review', 'staff_report')",
            name="kind",
        ),
        CheckConstraint(
            "source IN ('app', 'web_form', 'staff_registered', 'system')", name="source"
        ),
        CheckConstraint(f"target_type IN ({_TARGET_TYPES})", name="target_type"),
        CheckConstraint(f"category IN ({_CATEGORIES})", name="category"),
        CheckConstraint("category IS NOT NULL OR kind = 'event_review'", name="category_required"),
        CheckConstraint(f"severity IN ({_SEVERITIES})", name="severity"),
        CheckConstraint(f"status IN ({_STATUSES})", name="status"),
        CheckConstraint("outcome IN ('action_taken', 'no_violation_found')", name="outcome"),
        CheckConstraint(
            "appeal_outcome IN ('upheld', 'rejected', 'resolved')", name="appeal_outcome"
        ),
        CheckConstraint(
            "close_reason IN ('appeal_window_elapsed', 'appeal_finished', "
            "'resolved_automatically', 'replied_final')",
            name="close_reason",
        ),
        CheckConstraint(
            "appeal_subject_type IN ('case_reply', 'moderation_decision', 'automated_decision')",
            name="appeal_subject_type",
        ),
        CheckConstraint(r"case_number ~ '^KZ-[0-9]{4}-[0-9]{6}$'", name="case_number"),
        CheckConstraint(
            "kind NOT IN ('report', 'appeal', 'guest_complaint') "
            "OR ((reporter_user_id IS NOT NULL) <> (reporter_email IS NOT NULL))",
            name="reporter_exclusive",
        ),
        CheckConstraint(
            "reporter_email IS NULL OR kind = 'guest_complaint'", name="reporter_email_kind"
        ),
        CheckConstraint(
            "description IS NULL OR char_length(description) BETWEEN 20 AND 1000",
            name="description",
        ),
        CheckConstraint("NOT happened_offline OR offline_date IS NOT NULL", name="offline_date"),
        CheckConstraint(
            "reply_text IS NULL OR char_length(reply_text) BETWEEN 1 AND 4000", name="reply_text"
        ),
        CheckConstraint("status <> 'answered' OR reply_text IS NOT NULL", name="answered_reply"),
        CheckConstraint("(target_type = 'platform') = (target_id IS NULL)", name="target_id"),
        CheckConstraint(
            "NOT is_depicted_person OR (category = 'r13' "
            "AND target_type IN ('avatar', 'cover_photo', 'photo'))",
            name="depicted_person",
        ),
        CheckConstraint("category <> 'r10' OR source = 'system'", name="category_system"),
        CheckConstraint(
            "kind <> 'appeal' OR appeal_subject_type IS NOT NULL", name="appeal_subject"
        ),
        Index(
            "uq_report_case_open_duplicate",
            "reporter_user_id",
            "target_type",
            text(f"coalesce(target_id, {_NIL_UUID})"),
            "category",
            unique=True,
            postgresql_where=text(
                "kind = 'report' AND status <> 'closed' AND target_type <> 'message'"
            ),
        ),
        Index(
            "uq_report_case_open_message_duplicate",
            "reporter_user_id",
            "target_id",
            unique=True,
            postgresql_where=text(
                "kind = 'report' AND target_type = 'message' AND status <> 'closed'"
            ),
        ),
        Index(
            "uq_report_case_appeal_case",
            "appeal_of_case_id",
            unique=True,
            postgresql_where=text("kind = 'appeal'"),
        ),
        Index(
            "uq_report_case_appeal_action",
            "appeal_of_action_id",
            unique=True,
            postgresql_where=text("kind = 'appeal'"),
        ),
        Index(
            "uq_report_case_appeal_automated_decision",
            "appeal_of_automated_decision_id",
            unique=True,
            postgresql_where=text("kind = 'appeal'"),
        ),
        Index(
            "uq_report_case_event_review_round",
            "target_id",
            "review_round",
            unique=True,
            postgresql_where=text("kind = 'event_review'"),
        ),
        Index(
            "ix_report_case_queue",
            "status",
            "due_at",
            postgresql_where=text("status IN ('received', 'triaged', 'decided')"),
        ),
        Index("ix_report_case_reporter", "reporter_user_id", text("created_at DESC")),
        Index("ix_report_case_target_owner", "target_owner_user_id", text("created_at DESC")),
        Index(
            "ix_report_case_invitation_spam",
            "target_owner_user_id",
            "created_at",
            postgresql_where=text("target_type = 'invitation' AND category = 'r11'"),
        ),
        Index(
            "ix_report_case_retention",
            "retention_until",
            postgresql_where=text("retention_until IS NOT NULL"),
        ),
        Index(
            "ix_report_case_group",
            "group_id",
            "created_at",
            postgresql_where=text("group_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = _uuid_pk()
    case_number: Mapped[str] = mapped_column(String(14), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    reply_template_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_reply_template.id"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    reporter_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reporter_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    target_owner_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    snapshot_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_target_snapshot.id"), nullable=True
    )
    category: Mapped[str | None] = mapped_column(String(3), nullable=True)
    severity: Mapped[str | None] = mapped_column(String(2), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    happened_offline: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    offline_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    contact_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_depicted_person: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="received", server_default="received"
    )
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    appeal_outcome: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reply_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_by_staff_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    appeal_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    triaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(24), nullable=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    target_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    triage_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deadline_alerted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    overdue_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    appeal_subject_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    appeal_of_case_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_case.id"), nullable=True
    )
    # The two references below close a cycle with `moderation_action` and `automated_decision`;
    # the migration adds them after those tables exist.
    appeal_of_action_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("moderation_action.id", use_alter=True),
        nullable=True,
    )
    appeal_of_automated_decision_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("automated_decision.id"), nullable=True
    )
    group_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_case_group.id"), nullable=True
    )
    assignee_staff_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    is_bad_faith: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    review_round: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
        onupdate=utc_now,
    )


class ReportCaseStatusHistoryModel(Base):
    """Append-only timeline of a case (reports.md §2.2)."""

    __tablename__ = "report_case_status_history"
    __table_args__ = (
        CheckConstraint(f"status IN ({_STATUSES})", name="status"),
        Index("ix_report_case_status_history_case", "case_id", "occurred_at"),
    )

    id: Mapped[UUID] = _uuid_pk()
    case_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_case.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    actor_staff_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class ReportCaseEvidenceModel(Base):
    """Up to three evidence images of a case (reports.md §2.5)."""

    __tablename__ = "report_case_evidence"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 3", name="position"),
        UniqueConstraint("case_id", "position"),
    )

    case_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_case.id"), primary_key=True
    )
    media_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class ModerationActionModel(Base):
    """Immutable log of every decision with an effect (reports.md §2.7)."""

    __tablename__ = "moderation_action"
    __table_args__ = (
        CheckConstraint("actor_kind IN ('staff', 'system')", name="actor_kind"),
        CheckConstraint("actor_kind <> 'staff' OR actor_staff_id IS NOT NULL", name="actor_staff"),
        CheckConstraint(
            "action_type IN ('approve_event', 'decline_event', 'hide_content', 'remove_content', "
            "'hide_profile_photo', 'unpublish_event', 'cancel_event', 'warn', 'restrict', "
            "'suspend', 'ban', 'restore', 'lift_automated_decision')",
            name="action_type",
        ),
        CheckConstraint(
            "restriction_kind IN ('no_public_event_creation', 'approval_only_joining', "
            "'invitation_cooldown')",
            name="restriction_kind",
        ),
        CheckConstraint(
            "action_type <> 'restrict' OR restriction_kind IS NOT NULL", name="restrict_kind"
        ),
        CheckConstraint(f"target_type IN ({_ACTION_TARGET_TYPES})", name="target_type"),
        CheckConstraint(f"severity IN ({_SEVERITIES})", name="severity"),
        CheckConstraint(
            f"action_type IN ({_NO_RULE_ACTIONS}) OR rule_code IS NOT NULL", name="rule_code_set"
        ),
        CheckConstraint(r"rule_code ~ '^(P([1-9]|1[0-9])|R([1-9]|1[0-7]))$'", name="rule_code"),
        CheckConstraint(
            f"action_type IN ({_NO_RULE_ACTIONS}) OR reason IS NOT NULL", name="reason_set"
        ),
        CheckConstraint("char_length(reason) BETWEEN 1 AND 2000", name="reason"),
        CheckConstraint(
            "restore_reason IN ('appeal_upheld', 'moderator_lifted')", name="restore_reason"
        ),
        CheckConstraint(
            "rejection_reason IN ('state_changed', 'review_round_changed', 'already_applied')",
            name="rejection_reason",
        ),
        CheckConstraint(
            "age_check_outcome IN ('confirmed_minor', 'refuted', 'expired')",
            name="age_check_outcome",
        ),
        Index("ix_moderation_action_subject", "subject_user_id", text("created_at DESC")),
        Index(
            "ix_moderation_action_starts",
            "starts_at",
            postgresql_where=text("applied_emitted_at IS NULL"),
        ),
        Index(
            "ix_moderation_action_ends",
            "ends_at",
            postgresql_where=text("ended_emitted_at IS NULL AND ends_at IS NOT NULL"),
        ),
        Index(
            "ix_moderation_action_appeal_until",
            "appeal_until",
            postgresql_where=text(
                "finalized_emitted_at IS NULL "
                "AND action_type IN ('hide_profile_photo', 'hide_content')"
            ),
        ),
        Index("ix_moderation_action_target", "target_type", "target_id"),
        Index("ix_moderation_action_case", "case_id"),
    )

    id: Mapped[UUID] = _uuid_pk()
    case_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_case.id"), nullable=True
    )
    group_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_case_group.id"), nullable=True
    )
    actor_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    actor_staff_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    action_type: Mapped[str] = mapped_column(String(24), nullable=False)
    restriction_kind: Mapped[str | None] = mapped_column(String(28), nullable=True)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    subject_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    rule_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str | None] = mapped_column(String(2), nullable=True)
    is_interim: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_suspected_minor: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    expected_target_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    review_round: Mapped[int | None] = mapped_column(Integer, nullable=True)
    restore_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(24), nullable=True)
    age_check_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    age_check_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    age_check_decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    age_check_decided_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    appeal_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reverts_action_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("moderation_action.id"), nullable=True
    )
    automated_decision_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("automated_decision.id"), nullable=True
    )
    evidence_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    authority_order_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    police_report_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = _created_at()
    applied_emitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_emitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finalized_emitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class StopWordModel(Base):
    """A term of the stop-word list (reports.md §2.9)."""

    __tablename__ = "stop_word"
    __table_args__ = (
        CheckConstraint("char_length(term) BETWEEN 1 AND 100", name="term"),
        CheckConstraint("language IN ('ru', 'kk', 'en')", name="language"),
        CheckConstraint("severity IN ('clear', 'ambiguous')", name="severity"),
        Index(
            "uq_stop_word_active_term",
            "normalized_term",
            "language",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = _uuid_pk()
    term: Mapped[str] = mapped_column(String(100), nullable=False)
    normalized_term: Mapped[str] = mapped_column(String(100), nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False)
    severity: Mapped[str] = mapped_column(String(9), nullable=False)
    added_by_staff_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    updated_by_staff_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReportCasePoliceReportModel(Base):
    """Append-only record of a report to the police (reports.md §2.12)."""

    __tablename__ = "report_case_police_reports"
    __table_args__ = (Index("ix_report_case_police_reports_case", "case_id"),)

    id: Mapped[UUID] = _uuid_pk()
    case_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("report_case.id"), nullable=False
    )
    police_report_ref: Mapped[str] = mapped_column(String(100), nullable=False)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    recorded_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
