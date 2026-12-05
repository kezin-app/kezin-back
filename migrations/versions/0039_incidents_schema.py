"""incidents schema

The four tables of incidents.md §2 (BRQ-13 S5, R6, 4.7): `incidents`, `incident_steps`
(append-only), `incident_user_notices` (append-only, recipients erased after 12 months, D-27) and
`incident_counter` (gap-free `INC-YYYY-NNN` numbers). Enums are CHECK constraints. Staff and user
ids are plain references with no foreign key; the two foreign keys stay inside the module.

Immutability (BRQ-13 R6; SPEC DEC-I8) is enforced by triggers, because local development and the
test stack run with one database role:

- `incidents`: UPDATE of a business column is refused; `status` only moves forward in the order
  of incidents.md §3; `classification` never goes back to `undetermined`; every other lifecycle
  column is set once; a closed incident refuses every UPDATE. DELETE and TRUNCATE are refused.
- `incident_steps`: UPDATE, DELETE and TRUNCATE are refused.
- `incident_user_notices`: UPDATE is refused except emptying `user_ids` with every other column
  unchanged (the D-27 erasure); DELETE and TRUNCATE are refused.
- `incident_counter`: `last_value` stays or moves up by exactly one (gap-free numbers) and
  `year` never changes; DELETE and TRUNCATE are refused.

Error messages name the table and the column, never a value: incident text may hold third-party
personal data. A test harness that must empty the tables sets `session_replication_role =
replica`, which needs a superuser and skips these triggers.

Deploy concern, not built here: the application role should get INSERT, SELECT and UPDATE only
(no DELETE or TRUNCATE) on the four tables.

The downgrade drops the tables, their triggers and the trigger functions.

Revision ID: 0039_incidents_schema
Revises: 0038_plans_schema
Create Date: 2026-12-05 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0039_incidents_schema"
down_revision: str | Sequence[str] | None = "0038_plans_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "'open', 'contained', 'authority_notified', 'users_notified', 'remediated', 'closed'"
CLASSIFICATIONS = "'undetermined', 'personal_data_breach', 'not_personal_data_breach'"
STEP_KINDS = (
    "'contain', 'assess', 'notify_authority', 'notify_users', 'remediate', 'document', 'note'"
)
EMPTY_ARRAY = sa.text("'{}'")

REFUSE_CHANGE_FUNCTION = """
CREATE FUNCTION incidents_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is refused: incident entries are never edited or deleted',
        TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

GUARD_INCIDENT_UPDATE_FUNCTION = """
CREATE FUNCTION incidents_guard_update() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    status_order CONSTANT text[] := ARRAY[
        'open', 'contained', 'authority_notified', 'users_notified', 'remediated', 'closed'
    ];
    business_columns CONSTANT text[] := ARRAY[
        'id', 'incident_number', 'title', 'description', 'discovered_at', 'registered_at',
        'registered_by', 'responsible_person', 'systems', 'data_categories',
        'subjects_count_estimate', 'consequences', 'authority_due_at'
    ];
    set_once_columns CONSTANT text[] := ARRAY[
        'alerted_75_at', 'overdue_alerted_at', 'authority_notified_at', 'users_notified_at',
        'root_cause', 'fix', 'not_breach_justification', 'closed_at', 'closed_by'
    ];
    old_row jsonb := to_jsonb(OLD);
    new_row jsonb := to_jsonb(NEW);
    column_name text;
BEGIN
    IF OLD.status = 'closed' THEN
        RAISE EXCEPTION 'UPDATE on incidents is refused: the incident is closed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    FOREACH column_name IN ARRAY business_columns LOOP
        IF old_row -> column_name IS DISTINCT FROM new_row -> column_name THEN
            RAISE EXCEPTION 'UPDATE of incidents.% is refused: business columns never change',
                column_name
                USING ERRCODE = 'restrict_violation';
        END IF;
    END LOOP;
    IF array_position(status_order, NEW.status::text)
            < array_position(status_order, OLD.status::text) THEN
        RAISE EXCEPTION 'UPDATE of incidents.status is refused: the status only moves forward'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.classification <> 'undetermined' AND NEW.classification = 'undetermined' THEN
        RAISE EXCEPTION
            'UPDATE of incidents.classification is refused: an assessed incident stays assessed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    FOREACH column_name IN ARRAY set_once_columns LOOP
        IF jsonb_typeof(old_row -> column_name) <> 'null'
                AND old_row -> column_name IS DISTINCT FROM new_row -> column_name THEN
            RAISE EXCEPTION 'UPDATE of incidents.% is refused: the column is set once',
                column_name
                USING ERRCODE = 'restrict_violation';
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$
"""

GUARD_NOTICE_UPDATE_FUNCTION = """
CREATE FUNCTION incident_user_notices_guard_update() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF cardinality(NEW.user_ids) = 0
            AND (to_jsonb(NEW) - 'user_ids') = (to_jsonb(OLD) - 'user_ids') THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION
        'UPDATE on incident_user_notices is refused: only the erasure of user_ids is allowed'
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

GUARD_COUNTER_UPDATE_FUNCTION = """
CREATE FUNCTION incident_counter_guard_update() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.year = OLD.year AND NEW.last_value IN (OLD.last_value, OLD.last_value + 1) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'UPDATE on incident_counter is refused: numbers move forward one at a time'
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

FUNCTIONS = (
    REFUSE_CHANGE_FUNCTION,
    GUARD_INCIDENT_UPDATE_FUNCTION,
    GUARD_NOTICE_UPDATE_FUNCTION,
    GUARD_COUNTER_UPDATE_FUNCTION,
)
FUNCTION_NAMES = (
    "incident_counter_guard_update",
    "incident_user_notices_guard_update",
    "incidents_guard_update",
    "incidents_refuse_change",
)
GUARDED_TABLES = ("incidents", "incident_steps", "incident_user_notices", "incident_counter")
TRIGGERS = (
    "CREATE TRIGGER trg_incidents_guard_update "
    "BEFORE UPDATE ON incidents "
    "FOR EACH ROW EXECUTE FUNCTION incidents_guard_update()",
    "CREATE TRIGGER trg_incident_steps_no_update "
    "BEFORE UPDATE ON incident_steps "
    "FOR EACH ROW EXECUTE FUNCTION incidents_refuse_change()",
    "CREATE TRIGGER trg_incident_user_notices_guard_update "
    "BEFORE UPDATE ON incident_user_notices "
    "FOR EACH ROW EXECUTE FUNCTION incident_user_notices_guard_update()",
    "CREATE TRIGGER trg_incident_counter_guard_update "
    "BEFORE UPDATE ON incident_counter "
    "FOR EACH ROW EXECUTE FUNCTION incident_counter_guard_update()",
    *(
        f"CREATE TRIGGER trg_{table}_no_delete "
        f"BEFORE DELETE ON {table} "
        "FOR EACH ROW EXECUTE FUNCTION incidents_refuse_change()"
        for table in GUARDED_TABLES
    ),
    *(
        f"CREATE TRIGGER trg_{table}_no_truncate "
        f"BEFORE TRUNCATE ON {table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION incidents_refuse_change()"
        for table in GUARDED_TABLES
    ),
)


def upgrade() -> None:
    _create_incidents()
    _create_steps()
    _create_user_notices()
    _create_counter()
    for function in FUNCTIONS:
        op.execute(function)
    for statement in TRIGGERS:
        op.execute(statement)


def downgrade() -> None:
    op.drop_table("incident_counter")
    op.drop_index("ix_incident_user_notices_incident", table_name="incident_user_notices")
    op.drop_table("incident_user_notices")
    op.drop_index("ix_incident_steps_incident_recorded", table_name="incident_steps")
    op.drop_table("incident_steps")
    op.drop_index("ix_incidents_status_authority_due", table_name="incidents")
    op.drop_table("incidents")
    for name in FUNCTION_NAMES:
        op.execute(f"DROP FUNCTION {name}()")


def _create_incidents() -> None:
    op.create_table(
        "incidents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("incident_number", sa.String(length=12), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "registered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("registered_by", sa.Uuid(), nullable=False),
        sa.Column("responsible_person", sa.String(length=200), nullable=False),
        sa.Column("systems", postgresql.ARRAY(sa.String(length=100)), nullable=False),
        sa.Column(
            "data_categories",
            postgresql.ARRAY(sa.String(length=100)),
            server_default=EMPTY_ARRAY,
            nullable=False,
        ),
        sa.Column("subjects_count_estimate", sa.Integer(), nullable=True),
        sa.Column("consequences", sa.Text(), nullable=True),
        sa.Column("authority_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="open", nullable=False),
        sa.Column(
            "classification", sa.String(length=28), server_default="undetermined", nullable=False
        ),
        sa.Column("alerted_75_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("overdue_alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("authority_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("users_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("root_cause", sa.Text(), nullable=True),
        sa.Column("fix", sa.Text(), nullable=True),
        sa.Column("not_breach_justification", sa.Text(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "incident_number ~ '^INC-[0-9]{4}-[0-9]{3}$'",
            name=op.f("ck_incidents_incident_number_format"),
        ),
        sa.CheckConstraint(
            "char_length(description) BETWEEN 10 AND 4000",
            name=op.f("ck_incidents_description_length"),
        ),
        sa.CheckConstraint(
            "cardinality(systems) >= 1", name=op.f("ck_incidents_systems_not_empty")
        ),
        sa.CheckConstraint(
            "subjects_count_estimate IS NULL OR subjects_count_estimate >= 0",
            name=op.f("ck_incidents_subjects_count_estimate"),
        ),
        sa.CheckConstraint(
            "discovered_at <= registered_at",
            name=op.f("ck_incidents_discovered_before_registered"),
        ),
        sa.CheckConstraint(
            "authority_due_at > discovered_at",
            name=op.f("ck_incidents_authority_due_after_discovery"),
        ),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_incidents_status")),
        sa.CheckConstraint(
            f"classification IN ({CLASSIFICATIONS})", name=op.f("ck_incidents_classification")
        ),
        sa.CheckConstraint(
            "status <> 'closed' OR (closed_at IS NOT NULL AND closed_by IS NOT NULL)",
            name=op.f("ck_incidents_closed_has_closer"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incidents")),
        sa.UniqueConstraint("incident_number", name=op.f("uq_incidents_incident_number")),
    )
    op.create_index(
        "ix_incidents_status_authority_due", "incidents", ["status", "authority_due_at"]
    )


def _create_steps() -> None:
    op.create_table(
        "incident_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("evidence_ref", sa.String(length=500), nullable=True),
        sa.Column("classification", sa.String(length=28), nullable=True),
        sa.Column("recorded_by", sa.Uuid(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(f"kind IN ({STEP_KINDS})", name=op.f("ck_incident_steps_kind")),
        sa.CheckConstraint(
            f"classification IS NULL OR classification IN ({CLASSIFICATIONS})",
            name=op.f("ck_incident_steps_classification"),
        ),
        sa.CheckConstraint(
            "kind <> 'assess' OR classification IS NOT NULL",
            name=op.f("ck_incident_steps_assess_has_classification"),
        ),
        sa.CheckConstraint("char_length(note) <= 4000", name=op.f("ck_incident_steps_note_length")),
        sa.CheckConstraint(
            "done_at <= recorded_at", name=op.f("ck_incident_steps_done_before_recorded")
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["incidents.id"],
            name=op.f("fk_incident_steps_incident_id_incidents"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incident_steps")),
    )
    op.create_index(
        "ix_incident_steps_incident_recorded", "incident_steps", ["incident_id", "recorded_at"]
    )


def _create_user_notices() -> None:
    op.create_table(
        "incident_user_notices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("audience", sa.String(length=16), nullable=False),
        sa.Column(
            "user_ids", postgresql.ARRAY(sa.Uuid()), server_default=EMPTY_ARRAY, nullable=False
        ),
        sa.Column("recipients_count", sa.Integer(), nullable=False),
        sa.Column("channels", postgresql.ARRAY(sa.String(length=8)), nullable=False),
        sa.Column("texts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_by", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "audience IN ('listed_users', 'all_active_users')",
            name=op.f("ck_incident_user_notices_audience"),
        ),
        sa.CheckConstraint(
            "cardinality(channels) >= 1", name=op.f("ck_incident_user_notices_channels_not_empty")
        ),
        sa.CheckConstraint(
            "channels <@ ARRAY['in_app', 'push', 'sms']::varchar[]",
            name=op.f("ck_incident_user_notices_channels_known"),
        ),
        sa.CheckConstraint(
            "recipients_count >= 0", name=op.f("ck_incident_user_notices_recipients_count")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(texts) = 'object' AND texts ?& ARRAY['ru', 'kk', 'en']",
            name=op.f("ck_incident_user_notices_texts_locales"),
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["incidents.id"],
            name=op.f("fk_incident_user_notices_incident_id_incidents"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incident_user_notices")),
    )
    op.create_index("ix_incident_user_notices_incident", "incident_user_notices", ["incident_id"])


def _create_counter() -> None:
    op.create_table(
        "incident_counter",
        sa.Column("year", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("last_value", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "last_value BETWEEN 0 AND 999", name=op.f("ck_incident_counter_last_value")
        ),
        sa.PrimaryKeyConstraint("year", name=op.f("pk_incident_counter")),
    )
