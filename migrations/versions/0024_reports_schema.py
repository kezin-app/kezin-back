"""reports schema

The 11 tables of reports.md §2: `report_case`, `report_case_status_history`,
`report_case_group`, `report_target_snapshot`, `report_case_evidence`, `report_case_counter`,
`moderation_action`, `automated_decision`, `stop_word`, `report_case_police_reports` and
`report_reply_template`, with their checks and indexes. Foreign keys stay inside the module;
every user, event, media, chat and invitation id is a plain reference. Additive only; the
downgrade drops the tables.

Revision ID: 0024_reports_schema
Revises: 0023_audits_schema
Create Date: 2026-11-30 10:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_reports_schema"
down_revision: str | Sequence[str] | None = "0023_audits_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "report_case_counter",
        sa.Column("year", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("last_value", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "last_value BETWEEN 0 AND 999999", name=op.f("ck_report_case_counter_last_value")
        ),
        sa.PrimaryKeyConstraint("year", name=op.f("pk_report_case_counter")),
    )
    op.create_table(
        "report_case_group",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("target_type", sa.String(length=20), nullable=True),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("subject_user_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=True),
        sa.Column(
            "opened_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("nearest_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('no_violation', 'warning', 'invitation_cooldown', 'other_action')",
            name=op.f("ck_report_case_group_decision"),
        ),
        sa.CheckConstraint(
            "kind <> 'target' OR (target_type IS NOT NULL AND target_id IS NOT NULL)",
            name=op.f("ck_report_case_group_target_kind_target"),
        ),
        sa.CheckConstraint(
            "kind IN ('target', 'invitation_sender')", name=op.f("ck_report_case_group_kind")
        ),
        sa.CheckConstraint(
            "status IN ('open', 'decided', 'replied', 'closed')",
            name=op.f("ck_report_case_group_status"),
        ),
        sa.CheckConstraint(
            "target_type IN ('event', 'user', 'avatar', 'cover_photo', 'message', 'invitation', 'platform', 'photo')",
            name=op.f("ck_report_case_group_target_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_case_group")),
    )
    op.create_index(
        "uq_report_case_group_invitation_sender_open",
        "report_case_group",
        ["subject_user_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'invitation_sender' AND status = 'open'"),
    )
    op.create_index(
        "uq_report_case_group_target_open",
        "report_case_group",
        ["target_type", "target_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'target' AND status = 'open'"),
    )
    op.create_table(
        "report_reply_template",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("purpose", sa.String(length=20), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.Column("texts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose IN ('report_reply', 'appeal_decision', 'invitation_file', 'guest_reply')",
            name=op.f("ck_report_reply_template_purpose"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_reply_template")),
        sa.UniqueConstraint("code", "version", name=op.f("uq_report_reply_template_code")),
    )
    op.create_table(
        "report_target_snapshot",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("target_type", sa.String(length=20), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("media_ids", sa.ARRAY(sa.Uuid()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "target_type IN ('event', 'user', 'avatar', 'cover_photo', 'message', 'invitation', 'platform', 'photo')",
            name=op.f("ck_report_target_snapshot_target_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_target_snapshot")),
    )
    op.create_table(
        "stop_word",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("term", sa.String(length=100), nullable=False),
        sa.Column("normalized_term", sa.String(length=100), nullable=False),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column("severity", sa.String(length=9), nullable=False),
        sa.Column("added_by_staff_id", sa.Uuid(), nullable=False),
        sa.Column(
            "added_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("updated_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("language IN ('ru', 'kk', 'en')", name=op.f("ck_stop_word_language")),
        sa.CheckConstraint(
            "severity IN ('clear', 'ambiguous')", name=op.f("ck_stop_word_severity")
        ),
        sa.CheckConstraint("char_length(term) BETWEEN 1 AND 100", name=op.f("ck_stop_word_term")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stop_word")),
    )
    op.create_index(
        "uq_stop_word_active_term",
        "stop_word",
        ["normalized_term", "language"],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_table(
        "automated_decision",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("decision_type", sa.String(length=24), nullable=False),
        sa.Column("source_module", sa.String(length=20), nullable=False),
        sa.Column("source_outbox_id", sa.Uuid(), nullable=True),
        sa.Column("subject_type", sa.String(length=20), nullable=True),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("subject_snapshot_id", sa.Uuid(), nullable=True),
        sa.Column("metric_name", sa.String(length=40), nullable=False),
        sa.Column("metric_value", sa.Integer(), nullable=False),
        sa.Column("metric_numerator", sa.Integer(), nullable=True),
        sa.Column("metric_denominator", sa.Integer(), nullable=True),
        sa.Column("threshold", sa.Integer(), nullable=False),
        sa.Column("unit", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=8), server_default="applied", nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lift_reason", sa.String(length=20), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision_type IN ('approval_only_joining', 'invitation_cooldown', 'event_auto_hide')",
            name=op.f("ck_automated_decision_decision_type"),
        ),
        sa.CheckConstraint(
            "lift_reason IN ('appeal_upheld', 'moderator_lifted', 'metric_recovered', 'expired')",
            name=op.f("ck_automated_decision_lift_reason"),
        ),
        sa.CheckConstraint(
            "metric_name IN ('attendance_last_10_confirmed', 'invitation_spam_reports_30d', 'stop_word_match')",
            name=op.f("ck_automated_decision_metric_name"),
        ),
        sa.CheckConstraint(
            "source_module IN ('participations', 'reports', 'events')",
            name=op.f("ck_automated_decision_source_module"),
        ),
        sa.CheckConstraint(
            "status IN ('applied', 'lifted')", name=op.f("ck_automated_decision_status")
        ),
        sa.CheckConstraint("unit IN ('percent', 'count')", name=op.f("ck_automated_decision_unit")),
        sa.ForeignKeyConstraint(
            ["subject_snapshot_id"],
            ["report_target_snapshot.id"],
            name=op.f("fk_automated_decision_subject_snapshot_id_report_target_snapshot"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_automated_decision")),
    )
    op.create_index(
        "ix_automated_decision_ends",
        "automated_decision",
        ["ends_at"],
        unique=False,
        postgresql_where=sa.text("status = 'applied' AND ends_at IS NOT NULL"),
    )
    op.create_index(
        "ix_automated_decision_user",
        "automated_decision",
        ["user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "uq_automated_decision_event_applied",
        "automated_decision",
        ["subject_id"],
        unique=True,
        postgresql_where=sa.text("decision_type = 'event_auto_hide' AND status = 'applied'"),
    )
    op.create_index(
        "uq_automated_decision_user_applied",
        "automated_decision",
        ["user_id", "decision_type"],
        unique=True,
        postgresql_where=sa.text("status = 'applied' AND decision_type <> 'event_auto_hide'"),
    )
    op.create_table(
        "report_case",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_number", sa.String(length=14), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reply_template_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("reporter_user_id", sa.Uuid(), nullable=True),
        sa.Column("reporter_email", sa.String(length=254), nullable=True),
        sa.Column("target_type", sa.String(length=20), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("target_owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("snapshot_id", sa.Uuid(), nullable=True),
        sa.Column("category", sa.String(length=3), nullable=False),
        sa.Column("severity", sa.String(length=2), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "happened_offline", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("offline_date", sa.Date(), nullable=True),
        sa.Column("contact_allowed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "is_depicted_person", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("status", sa.String(length=12), server_default="received", nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.Column("appeal_outcome", sa.String(length=10), nullable=True),
        sa.Column("reply_text", sa.Text(), nullable=True),
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replied_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("appeal_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("triaged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("close_reason", sa.String(length=24), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("triage_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deadline_alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("overdue_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("appeal_subject_type", sa.String(length=20), nullable=True),
        sa.Column("appeal_of_case_id", sa.Uuid(), nullable=True),
        sa.Column("appeal_of_action_id", sa.Uuid(), nullable=True),
        sa.Column("appeal_of_automated_decision_id", sa.Uuid(), nullable=True),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column("assignee_staff_id", sa.Uuid(), nullable=True),
        sa.Column("is_bad_faith", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("review_round", sa.Integer(), nullable=True),
        sa.Column("retention_until", sa.DateTime(timezone=True), nullable=True),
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
            "(target_type = 'platform') = (target_id IS NULL)",
            name=op.f("ck_report_case_target_id"),
        ),
        sa.CheckConstraint(
            "NOT is_depicted_person OR (category = 'r13' AND target_type IN ('avatar', 'cover_photo', 'photo'))",
            name=op.f("ck_report_case_depicted_person"),
        ),
        sa.CheckConstraint(
            "appeal_outcome IN ('upheld', 'rejected', 'resolved')",
            name=op.f("ck_report_case_appeal_outcome"),
        ),
        sa.CheckConstraint(
            "appeal_subject_type IN ('case_reply', 'moderation_decision', 'automated_decision')",
            name=op.f("ck_report_case_appeal_subject_type"),
        ),
        sa.CheckConstraint(
            "case_number ~ '^KZ-[0-9]{4}-[0-9]{6}$'", name=op.f("ck_report_case_case_number")
        ),
        sa.CheckConstraint(
            "category <> 'r10' OR source = 'system'", name=op.f("ck_report_case_category_system")
        ),
        sa.CheckConstraint(
            "category IN ('r1', 'r2', 'r3', 'r4', 'r5', 'r6', 'r7', 'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15', 'r16', 'r17')",
            name=op.f("ck_report_case_category"),
        ),
        sa.CheckConstraint(
            "close_reason IN ('appeal_window_elapsed', 'appeal_finished', 'resolved_automatically', 'replied_final')",
            name=op.f("ck_report_case_close_reason"),
        ),
        sa.CheckConstraint(
            "kind <> 'appeal' OR appeal_subject_type IS NOT NULL",
            name=op.f("ck_report_case_appeal_subject"),
        ),
        sa.CheckConstraint(
            "kind IN ('report', 'appeal', 'guest_complaint', 'event_review', 'staff_report')",
            name=op.f("ck_report_case_kind"),
        ),
        sa.CheckConstraint(
            "kind NOT IN ('report', 'appeal', 'guest_complaint') OR ((reporter_user_id IS NOT NULL) <> (reporter_email IS NOT NULL))",
            name=op.f("ck_report_case_reporter_exclusive"),
        ),
        sa.CheckConstraint(
            "outcome IN ('action_taken', 'no_violation_found')", name=op.f("ck_report_case_outcome")
        ),
        sa.CheckConstraint(
            "reporter_email IS NULL OR kind = 'guest_complaint'",
            name=op.f("ck_report_case_reporter_email_kind"),
        ),
        sa.CheckConstraint(
            "severity IN ('s1', 's2', 's3', 's4')", name=op.f("ck_report_case_severity")
        ),
        sa.CheckConstraint(
            "source IN ('app', 'web_form', 'staff_registered', 'system')",
            name=op.f("ck_report_case_source"),
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR reply_text IS NOT NULL",
            name=op.f("ck_report_case_answered_reply"),
        ),
        sa.CheckConstraint(
            "status IN ('received', 'triaged', 'decided', 'answered', 'appealed', 'closed')",
            name=op.f("ck_report_case_status"),
        ),
        sa.CheckConstraint(
            "target_type IN ('event', 'user', 'avatar', 'cover_photo', 'message', 'invitation', 'platform', 'photo')",
            name=op.f("ck_report_case_target_type"),
        ),
        sa.CheckConstraint(
            "NOT happened_offline OR offline_date IS NOT NULL",
            name=op.f("ck_report_case_offline_date"),
        ),
        sa.CheckConstraint(
            "description IS NULL OR char_length(description) BETWEEN 20 AND 1000",
            name=op.f("ck_report_case_description"),
        ),
        sa.CheckConstraint(
            "reply_text IS NULL OR char_length(reply_text) BETWEEN 1 AND 4000",
            name=op.f("ck_report_case_reply_text"),
        ),
        sa.ForeignKeyConstraint(
            ["appeal_of_automated_decision_id"],
            ["automated_decision.id"],
            name=op.f("fk_report_case_appeal_of_automated_decision_id_automated_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["appeal_of_case_id"],
            ["report_case.id"],
            name=op.f("fk_report_case_appeal_of_case_id_report_case"),
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["report_case_group.id"],
            name=op.f("fk_report_case_group_id_report_case_group"),
        ),
        sa.ForeignKeyConstraint(
            ["reply_template_id"],
            ["report_reply_template.id"],
            name=op.f("fk_report_case_reply_template_id_report_reply_template"),
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["report_target_snapshot.id"],
            name=op.f("fk_report_case_snapshot_id_report_target_snapshot"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_case")),
        sa.UniqueConstraint("case_number", name=op.f("uq_report_case_case_number")),
    )
    op.create_index(
        "ix_report_case_group",
        "report_case",
        ["group_id", "created_at"],
        unique=False,
        postgresql_where=sa.text("group_id IS NOT NULL"),
    )
    op.create_index(
        "ix_report_case_invitation_spam",
        "report_case",
        ["target_owner_user_id", "created_at"],
        unique=False,
        postgresql_where=sa.text("target_type = 'invitation' AND category = 'r11'"),
    )
    op.create_index(
        "ix_report_case_queue",
        "report_case",
        ["status", "due_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('received', 'triaged', 'decided')"),
    )
    op.create_index(
        "ix_report_case_reporter",
        "report_case",
        ["reporter_user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_report_case_retention",
        "report_case",
        ["retention_until"],
        unique=False,
        postgresql_where=sa.text("retention_until IS NOT NULL"),
    )
    op.create_index(
        "ix_report_case_target_owner",
        "report_case",
        ["target_owner_user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "uq_report_case_appeal_action",
        "report_case",
        ["appeal_of_action_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'appeal'"),
    )
    op.create_index(
        "uq_report_case_appeal_automated_decision",
        "report_case",
        ["appeal_of_automated_decision_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'appeal'"),
    )
    op.create_index(
        "uq_report_case_appeal_case",
        "report_case",
        ["appeal_of_case_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'appeal'"),
    )
    op.create_index(
        "uq_report_case_event_review_round",
        "report_case",
        ["target_id", "review_round"],
        unique=True,
        postgresql_where=sa.text("kind = 'event_review'"),
    )
    op.create_index(
        "uq_report_case_open_duplicate",
        "report_case",
        [
            "reporter_user_id",
            "target_type",
            sa.literal_column("coalesce(target_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "category",
        ],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'report' AND status <> 'closed' AND target_type <> 'message'"
        ),
    )
    op.create_index(
        "uq_report_case_open_message_duplicate",
        "report_case",
        ["reporter_user_id", "target_id"],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'report' AND target_type = 'message' AND status <> 'closed'"
        ),
    )
    op.create_table(
        "moderation_action",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column("actor_kind", sa.String(length=8), nullable=False),
        sa.Column("actor_staff_id", sa.Uuid(), nullable=True),
        sa.Column("action_type", sa.String(length=24), nullable=False),
        sa.Column("restriction_kind", sa.String(length=28), nullable=True),
        sa.Column("target_type", sa.String(length=20), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("subject_user_id", sa.Uuid(), nullable=True),
        sa.Column("rule_code", sa.String(length=3), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(length=2), nullable=True),
        sa.Column("is_interim", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "is_suspected_minor", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("expected_target_state", sa.String(length=16), nullable=True),
        sa.Column("review_round", sa.Integer(), nullable=True),
        sa.Column("restore_reason", sa.String(length=16), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(length=24), nullable=True),
        sa.Column("age_check_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("age_check_outcome", sa.String(length=16), nullable=True),
        sa.Column("age_check_decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("age_check_decided_by", sa.Uuid(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("appeal_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reverts_action_id", sa.Uuid(), nullable=True),
        sa.Column("automated_decision_id", sa.Uuid(), nullable=True),
        sa.Column("evidence_ref", sa.Text(), nullable=True),
        sa.Column("authority_order_ref", sa.String(length=200), nullable=True),
        sa.Column("police_report_ref", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("applied_emitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_emitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finalized_emitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "action_type <> 'restrict' OR restriction_kind IS NOT NULL",
            name=op.f("ck_moderation_action_restrict_kind"),
        ),
        sa.CheckConstraint(
            "action_type IN ('approve_event', 'decline_event', 'hide_content', 'remove_content', 'hide_profile_photo', 'unpublish_event', 'cancel_event', 'warn', 'restrict', 'suspend', 'ban', 'restore', 'lift_automated_decision')",
            name=op.f("ck_moderation_action_action_type"),
        ),
        sa.CheckConstraint(
            "action_type IN ('approve_event', 'restore') OR reason IS NOT NULL",
            name=op.f("ck_moderation_action_reason_set"),
        ),
        sa.CheckConstraint(
            "action_type IN ('approve_event', 'restore') OR rule_code IS NOT NULL",
            name=op.f("ck_moderation_action_rule_code_set"),
        ),
        sa.CheckConstraint(
            "actor_kind <> 'staff' OR actor_staff_id IS NOT NULL",
            name=op.f("ck_moderation_action_actor_staff"),
        ),
        sa.CheckConstraint(
            "actor_kind IN ('staff', 'system')", name=op.f("ck_moderation_action_actor_kind")
        ),
        sa.CheckConstraint(
            "age_check_outcome IN ('confirmed_minor', 'refuted', 'expired')",
            name=op.f("ck_moderation_action_age_check_outcome"),
        ),
        sa.CheckConstraint(
            "rejection_reason IN ('state_changed', 'review_round_changed', 'already_applied')",
            name=op.f("ck_moderation_action_rejection_reason"),
        ),
        sa.CheckConstraint(
            "restore_reason IN ('appeal_upheld', 'moderator_lifted')",
            name=op.f("ck_moderation_action_restore_reason"),
        ),
        sa.CheckConstraint(
            "restriction_kind IN ('no_public_event_creation', 'approval_only_joining', 'invitation_cooldown')",
            name=op.f("ck_moderation_action_restriction_kind"),
        ),
        sa.CheckConstraint(
            "rule_code ~ '^(P([1-9]|1[0-9])|R([1-9]|1[0-7]))$'",
            name=op.f("ck_moderation_action_rule_code"),
        ),
        sa.CheckConstraint(
            "severity IN ('s1', 's2', 's3', 's4')", name=op.f("ck_moderation_action_severity")
        ),
        sa.CheckConstraint(
            "target_type IN ('event', 'user', 'avatar', 'cover_photo', 'message', 'photo', 'invitation')",
            name=op.f("ck_moderation_action_target_type"),
        ),
        sa.CheckConstraint(
            "char_length(reason) BETWEEN 1 AND 2000", name=op.f("ck_moderation_action_reason")
        ),
        sa.ForeignKeyConstraint(
            ["automated_decision_id"],
            ["automated_decision.id"],
            name=op.f("fk_moderation_action_automated_decision_id_automated_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["case_id"], ["report_case.id"], name=op.f("fk_moderation_action_case_id_report_case")
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["report_case_group.id"],
            name=op.f("fk_moderation_action_group_id_report_case_group"),
        ),
        sa.ForeignKeyConstraint(
            ["reverts_action_id"],
            ["moderation_action.id"],
            name=op.f("fk_moderation_action_reverts_action_id_moderation_action"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_moderation_action")),
    )
    op.create_index(
        "ix_moderation_action_appeal_until",
        "moderation_action",
        ["appeal_until"],
        unique=False,
        postgresql_where=sa.text(
            "finalized_emitted_at IS NULL AND action_type IN ('hide_profile_photo', 'hide_content')"
        ),
    )
    op.create_index("ix_moderation_action_case", "moderation_action", ["case_id"], unique=False)
    op.create_index(
        "ix_moderation_action_ends",
        "moderation_action",
        ["ends_at"],
        unique=False,
        postgresql_where=sa.text("ended_emitted_at IS NULL AND ends_at IS NOT NULL"),
    )
    op.create_index(
        "ix_moderation_action_starts",
        "moderation_action",
        ["starts_at"],
        unique=False,
        postgresql_where=sa.text("applied_emitted_at IS NULL"),
    )
    op.create_index(
        "ix_moderation_action_subject",
        "moderation_action",
        ["subject_user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_moderation_action_target",
        "moderation_action",
        ["target_type", "target_id"],
        unique=False,
    )
    # `report_case` and `moderation_action` reference each other, so this key is added last.
    op.create_foreign_key(
        op.f("fk_report_case_appeal_of_action_id_moderation_action"),
        "report_case",
        "moderation_action",
        ["appeal_of_action_id"],
        ["id"],
    )
    op.create_table(
        "report_case_evidence",
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 1 AND 3", name=op.f("ck_report_case_evidence_position")
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["report_case.id"],
            name=op.f("fk_report_case_evidence_case_id_report_case"),
        ),
        sa.PrimaryKeyConstraint("case_id", "media_id", name=op.f("pk_report_case_evidence")),
        sa.UniqueConstraint("case_id", "position", name=op.f("uq_report_case_evidence_case_id")),
    )
    op.create_table(
        "report_case_police_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("police_report_ref", sa.String(length=100), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("recorded_by", sa.Uuid(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["report_case.id"],
            name=op.f("fk_report_case_police_reports_case_id_report_case"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_case_police_reports")),
    )
    op.create_index(
        "ix_report_case_police_reports_case",
        "report_case_police_reports",
        ["case_id"],
        unique=False,
    )
    op.create_table(
        "report_case_status_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("actor_staff_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "status IN ('received', 'triaged', 'decided', 'answered', 'appealed', 'closed')",
            name=op.f("ck_report_case_status_history_status"),
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["report_case.id"],
            name=op.f("fk_report_case_status_history_case_id_report_case"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_case_status_history")),
    )
    op.create_index(
        "ix_report_case_status_history_case",
        "report_case_status_history",
        ["case_id", "occurred_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_report_case_status_history_case", table_name="report_case_status_history")
    op.drop_table("report_case_status_history")
    op.drop_index("ix_report_case_police_reports_case", table_name="report_case_police_reports")
    op.drop_table("report_case_police_reports")
    op.drop_table("report_case_evidence")
    op.drop_constraint(
        op.f("fk_report_case_appeal_of_action_id_moderation_action"),
        "report_case",
        type_="foreignkey",
    )
    op.drop_index("ix_moderation_action_target", table_name="moderation_action")
    op.drop_index("ix_moderation_action_subject", table_name="moderation_action")
    op.drop_index(
        "ix_moderation_action_starts",
        table_name="moderation_action",
        postgresql_where=sa.text("applied_emitted_at IS NULL"),
    )
    op.drop_index(
        "ix_moderation_action_ends",
        table_name="moderation_action",
        postgresql_where=sa.text("ended_emitted_at IS NULL AND ends_at IS NOT NULL"),
    )
    op.drop_index("ix_moderation_action_case", table_name="moderation_action")
    op.drop_index(
        "ix_moderation_action_appeal_until",
        table_name="moderation_action",
        postgresql_where=sa.text(
            "finalized_emitted_at IS NULL AND action_type IN ('hide_profile_photo', 'hide_content')"
        ),
    )
    op.drop_table("moderation_action")
    op.drop_index(
        "uq_report_case_open_message_duplicate",
        table_name="report_case",
        postgresql_where=sa.text(
            "kind = 'report' AND target_type = 'message' AND status <> 'closed'"
        ),
    )
    op.drop_index(
        "uq_report_case_open_duplicate",
        table_name="report_case",
        postgresql_where=sa.text(
            "kind = 'report' AND status <> 'closed' AND target_type <> 'message'"
        ),
    )
    op.drop_index(
        "uq_report_case_event_review_round",
        table_name="report_case",
        postgresql_where=sa.text("kind = 'event_review'"),
    )
    op.drop_index(
        "uq_report_case_appeal_case",
        table_name="report_case",
        postgresql_where=sa.text("kind = 'appeal'"),
    )
    op.drop_index(
        "uq_report_case_appeal_automated_decision",
        table_name="report_case",
        postgresql_where=sa.text("kind = 'appeal'"),
    )
    op.drop_index(
        "uq_report_case_appeal_action",
        table_name="report_case",
        postgresql_where=sa.text("kind = 'appeal'"),
    )
    op.drop_index("ix_report_case_target_owner", table_name="report_case")
    op.drop_index(
        "ix_report_case_retention",
        table_name="report_case",
        postgresql_where=sa.text("retention_until IS NOT NULL"),
    )
    op.drop_index("ix_report_case_reporter", table_name="report_case")
    op.drop_index(
        "ix_report_case_queue",
        table_name="report_case",
        postgresql_where=sa.text("status IN ('received', 'triaged', 'decided')"),
    )
    op.drop_index(
        "ix_report_case_invitation_spam",
        table_name="report_case",
        postgresql_where=sa.text("target_type = 'invitation' AND category = 'r11'"),
    )
    op.drop_index(
        "ix_report_case_group",
        table_name="report_case",
        postgresql_where=sa.text("group_id IS NOT NULL"),
    )
    op.drop_table("report_case")
    op.drop_index(
        "uq_automated_decision_user_applied",
        table_name="automated_decision",
        postgresql_where=sa.text("status = 'applied' AND decision_type <> 'event_auto_hide'"),
    )
    op.drop_index(
        "uq_automated_decision_event_applied",
        table_name="automated_decision",
        postgresql_where=sa.text("decision_type = 'event_auto_hide' AND status = 'applied'"),
    )
    op.drop_index("ix_automated_decision_user", table_name="automated_decision")
    op.drop_index(
        "ix_automated_decision_ends",
        table_name="automated_decision",
        postgresql_where=sa.text("status = 'applied' AND ends_at IS NOT NULL"),
    )
    op.drop_table("automated_decision")
    op.drop_index(
        "uq_stop_word_active_term",
        table_name="stop_word",
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.drop_table("stop_word")
    op.drop_table("report_target_snapshot")
    op.drop_table("report_reply_template")
    op.drop_index(
        "uq_report_case_group_target_open",
        table_name="report_case_group",
        postgresql_where=sa.text("kind = 'target' AND status = 'open'"),
    )
    op.drop_index(
        "uq_report_case_group_invitation_sender_open",
        table_name="report_case_group",
        postgresql_where=sa.text("kind = 'invitation_sender' AND status = 'open'"),
    )
    op.drop_table("report_case_group")
    op.drop_table("report_case_counter")
