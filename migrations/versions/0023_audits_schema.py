"""audits schema

The audits contract schema (audits.md §2.1, §2.2, Q-AUDITS-2, D-28): `audit_action_entries`
(append-only, never purged, hash chain) and `audit_access_entries` (append-only, purged after
12 months). Enums are CHECK constraints. There are no cross-module foreign keys: `actor_id`,
`session_id`, `case_id` and `object_id` belong to other modules.

Immutability (BRQ-13 R6, AC6) is enforced by triggers, because local development and the test
stack run with one database role:

- `audit_action_entries` refuses UPDATE, DELETE and TRUNCATE.
- `audit_access_entries` refuses UPDATE. DELETE and TRUNCATE are refused unless the transaction
  has run `SET LOCAL kezin.audit_purge = 'on'`, which only the purge job does (story 9.4).

`kezin.audit_purge` is a plain setting that any session may set, so it only prevents accidents;
the real enforcement is the deploy role split below. A test harness that must empty the tables sets `session_replication_role = replica`, which needs
a superuser and skips these triggers.

Deploy concern, not built here: the application role should get INSERT and SELECT only on both
tables, and DELETE on `audit_access_entries` only for the role the purge job connects with.

The downgrade drops both tables, their triggers and the two trigger functions.

Revision ID: 0023_audits_schema
Revises: 0013_users_template_retirement
Create Date: 2026-11-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_audits_schema"
down_revision: str | Sequence[str] | None = "0022_auth_staff_credentials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STAFF_ROLES_CHECK = "actor_role IN ('super_admin', 'admin', 'moderator', 'support')"
ACCESS_KINDS_CHECK = (
    "access_kind IN ('profile_view', 'case_view', 'event_view', 'blocks_view', "
    "'invitation_file_view', 'phone_search', 'data_export', 'deletion', 'csv_export', "
    "'access_log_view')"
)
ACTION_FORMAT_CHECK = "action ~ '^[a-z_]+\\.[a-z_]+\\.[a-z_]+$'"
JSON_OBJECT_DEFAULT = sa.text("'{}'::jsonb")

REFUSE_CHANGE_FUNCTION = """
CREATE FUNCTION audit_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is refused: the audit log is append-only', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$
"""
REFUSE_UNLESS_PURGE_FUNCTION = """
CREATE FUNCTION audit_refuse_unless_purge() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF coalesce(current_setting('kezin.audit_purge', true), '') = 'on' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NULL;
    END IF;
    RAISE EXCEPTION '% on % is refused outside the purge job', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$
"""
TRIGGERS = (
    "CREATE TRIGGER trg_audit_action_entries_no_change "
    "BEFORE UPDATE OR DELETE ON audit_action_entries "
    "FOR EACH ROW EXECUTE FUNCTION audit_refuse_change()",
    "CREATE TRIGGER trg_audit_action_entries_no_truncate "
    "BEFORE TRUNCATE ON audit_action_entries "
    "FOR EACH STATEMENT EXECUTE FUNCTION audit_refuse_change()",
    "CREATE TRIGGER trg_audit_access_entries_no_update "
    "BEFORE UPDATE ON audit_access_entries "
    "FOR EACH ROW EXECUTE FUNCTION audit_refuse_change()",
    "CREATE TRIGGER trg_audit_access_entries_purge_only_delete "
    "BEFORE DELETE ON audit_access_entries "
    "FOR EACH ROW EXECUTE FUNCTION audit_refuse_unless_purge()",
    "CREATE TRIGGER trg_audit_access_entries_purge_only_truncate "
    "BEFORE TRUNCATE ON audit_access_entries "
    "FOR EACH STATEMENT EXECUTE FUNCTION audit_refuse_unless_purge()",
)


def upgrade() -> None:
    _create_action_entries()
    _create_access_entries()
    op.execute(REFUSE_CHANGE_FUNCTION)
    op.execute(REFUSE_UNLESS_PURGE_FUNCTION)
    for statement in TRIGGERS:
        op.execute(statement)


def downgrade() -> None:
    op.drop_table("audit_access_entries")
    op.drop_table("audit_action_entries")
    op.execute("DROP FUNCTION audit_refuse_unless_purge()")
    op.execute("DROP FUNCTION audit_refuse_change()")


def _create_action_entries() -> None:
    op.create_table(
        "audit_action_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_kind", sa.String(length=6), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("actor_role", sa.String(length=16), nullable=True),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("is_emergency", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("module", sa.String(length=32), nullable=False),
        sa.Column("object_type", sa.String(length=40), nullable=False),
        sa.Column("object_id", sa.Uuid(), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("rule_code", sa.String(length=3), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("evidence_ref", sa.String(length=500), nullable=True),
        sa.Column("authority_order_ref", sa.String(length=200), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=JSON_OBJECT_DEFAULT,
            nullable=False,
        ),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("prev_hash", sa.CHAR(length=64), nullable=True),
        sa.Column("entry_hash", sa.CHAR(length=64), nullable=False),
        sa.CheckConstraint(
            "actor_kind IN ('staff', 'system')", name=op.f("ck_audit_action_entries_actor_kind")
        ),
        sa.CheckConstraint(STAFF_ROLES_CHECK, name=op.f("ck_audit_action_entries_actor_role")),
        sa.CheckConstraint(ACTION_FORMAT_CHECK, name=op.f("ck_audit_action_entries_action")),
        sa.CheckConstraint(
            "char_length(reason) <= 2000", name=op.f("ck_audit_action_entries_reason")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_action_entries")),
        sa.UniqueConstraint("seq", name=op.f("uq_audit_action_entries_seq")),
    )
    op.create_index(
        "ix_audit_action_entries_occurred_at",
        "audit_action_entries",
        [sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_audit_action_entries_actor",
        "audit_action_entries",
        ["actor_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_audit_action_entries_object",
        "audit_action_entries",
        ["object_type", "object_id", sa.text("occurred_at DESC")],
    )
    op.create_index("ix_audit_action_entries_case", "audit_action_entries", ["case_id"])
    op.create_index(
        "ix_audit_action_entries_emergency",
        "audit_action_entries",
        ["is_emergency"],
        postgresql_where=sa.text("is_emergency"),
    )


def _create_access_entries() -> None:
    op.create_table(
        "audit_access_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("actor_role", sa.String(length=16), nullable=False),
        sa.Column("is_emergency", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("access_kind", sa.String(length=24), nullable=False),
        sa.Column("object_type", sa.String(length=40), nullable=False),
        sa.Column("object_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=JSON_OBJECT_DEFAULT,
            nullable=False,
        ),
        sa.Column("purge_after", sa.Date(), nullable=False),
        sa.CheckConstraint(STAFF_ROLES_CHECK, name=op.f("ck_audit_access_entries_actor_role")),
        sa.CheckConstraint(ACCESS_KINDS_CHECK, name=op.f("ck_audit_access_entries_access_kind")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_access_entries")),
    )
    op.create_index(
        "ix_audit_access_entries_actor",
        "audit_access_entries",
        ["actor_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_audit_access_entries_object",
        "audit_access_entries",
        ["object_type", "object_id", sa.text("occurred_at DESC")],
    )
    op.create_index("ix_audit_access_entries_purge_after", "audit_access_entries", ["purge_after"])
