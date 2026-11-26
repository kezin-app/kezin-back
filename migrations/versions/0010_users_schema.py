"""users schema

The users contract schema (users.md §2.1-§2.8, without `user_data_subject_requests`): `users`
gains the account and profile columns, the contract role and status values and
`ck_users_app_profile` (added `NOT VALID`, validated in story 11); seven tables are created.
The database copy of `ck_users_app_profile` exempts rows created before the upgrade ran
(`created_at` earlier than the upgrade time), so writes to migrated template rows without a
profile keep working until story 11; every row created afterwards must carry the profile.
The template `email`, `is_verified`, `user_profiles` and `user_preferences` stay until story 11.

Template rows are migrated (users-design.md §Migrations): `blocked` becomes a `ban` hold,
`deletion_requested` a `user_deletions` row plus a `deletion` hold, `deleted` sets `deleted_at`;
the profile name becomes `display_name` and the preferences language `interface_language`.
The derived status columns are then recomputed once for every row. The revision is frozen: it
copies the Monday-Friday working-day rule instead of importing app code.

The downgrade reverses it: `banned` and `suspended` become `blocked`, staff roles the template
does not know become `user`, and a null e-mail gets a placeholder. `pg_trgm` is kept, like
postgis.

Revision ID: 0010_users_schema
Revises: 0009_drop_template_auth_tables
Create Date: 2026-11-26 18:00:00.000000
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_users_schema"
down_revision: str | Sequence[str] | None = "0009_drop_template_auth_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALMATY = ZoneInfo("Asia/Almaty")
ERASURE_WORKING_DAYS = 15
MIGRATION_REASON_CODE = "template_migration"
APP_PROFILE_CHECK = (
    "role <> 'user' OR status = 'deleted' OR "
    "(display_name IS NOT NULL AND date_of_birth IS NOT NULL AND city_id IS NOT NULL)"
)
_USERS_CHECKS = {
    "ck_users_role": "role IN ('user', 'support', 'moderator', 'admin', 'super_admin')",
    "ck_users_status": (
        "status IN ('active', 'suspended', 'banned', 'deletion_requested', 'deleted')"
    ),
    "ck_users_gender": "gender IN ('female', 'male')",
    "ck_users_spoken_languages": "spoken_languages <@ ARRAY['ru', 'kk', 'en', 'other']::varchar[]",
    "ck_users_interface_language": "interface_language IN ('system', 'ru', 'kk', 'en')",
    "ck_users_effective_language": "effective_language IN ('ru', 'kk', 'en')",
    "ck_users_feed_mode": "feed_mode IN ('personalized', 'non_personalized')",
    "ck_users_commercial_set_by": "commercial_set_by IN ('user', 'moderator')",
}
_NEW_USERS_COLUMNS = (
    "status_until",
    "status_reason_code",
    "status_case_id",
    "display_name",
    "date_of_birth",
    "gender",
    "city_id",
    "interest_ids",
    "spoken_languages",
    "interface_language",
    "effective_language",
    "feed_mode",
    "avatar_media_id",
    "cover_media_id",
    "is_commercial",
    "commercial_set_by",
    "commercial_set_at",
    "deletion_requested_at",
    "deletion_due_on",
    "deleted_at",
    "updated_at",
)


def add_working_days(start: datetime, days: int) -> datetime:
    """Monday-Friday in Asia/Almaty, keeping the local time of day (frozen copy)."""
    if days < 0:
        raise ValueError("days must not be negative")
    current = start.astimezone(ALMATY)
    remaining = days
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def _deletion_due_on(now: datetime) -> date:
    return add_working_days(now, ERASURE_WORKING_DAYS).date()


def upgrade() -> None:
    now = datetime.now(UTC)
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    _reshape_users()
    _create_tables()
    _migrate_template_rows(now)
    _recompute_derived_status()
    op.execute(
        f"ALTER TABLE users ADD CONSTRAINT ck_users_app_profile CHECK ({APP_PROFILE_CHECK} "
        f"OR created_at < '{now.isoformat()}'::timestamptz) NOT VALID"
    )


def _reshape_users() -> None:
    op.alter_column("users", "email", existing_type=sa.String(length=320), nullable=True)
    op.execute("UPDATE users SET status = 'banned' WHERE status = 'blocked'")
    op.alter_column(
        "users",
        "role",
        existing_type=sa.String(length=32),
        type_=sa.String(length=16),
        existing_nullable=False,
        existing_server_default="user",
    )
    op.alter_column(
        "users",
        "status",
        existing_type=sa.String(length=32),
        type_=sa.String(length=20),
        existing_nullable=False,
        existing_server_default="active",
    )
    op.add_column("users", sa.Column("status_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("status_reason_code", sa.String(length=40), nullable=True))
    op.add_column("users", sa.Column("status_case_id", sa.Uuid(), nullable=True))
    op.add_column("users", sa.Column("display_name", sa.String(length=40), nullable=True))
    op.add_column("users", sa.Column("date_of_birth", sa.Date(), nullable=True))
    op.add_column("users", sa.Column("gender", sa.String(length=6), nullable=True))
    op.add_column("users", sa.Column("city_id", sa.Uuid(), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "interest_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "spoken_languages",
            postgresql.ARRAY(sa.String(length=5)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "interface_language", sa.String(length=6), server_default="system", nullable=False
        ),
    )
    op.add_column(
        "users",
        sa.Column("effective_language", sa.String(length=2), server_default="ru", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("feed_mode", sa.String(length=16), server_default="personalized", nullable=False),
    )
    op.add_column("users", sa.Column("avatar_media_id", sa.Uuid(), nullable=True))
    op.add_column("users", sa.Column("cover_media_id", sa.Uuid(), nullable=True))
    op.add_column(
        "users",
        sa.Column("is_commercial", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("users", sa.Column("commercial_set_by", sa.String(length=9), nullable=True))
    op.add_column(
        "users", sa.Column("commercial_set_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "users", sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("users", sa.Column("deletion_due_on", sa.Date(), nullable=True))
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.alter_column("users", "effective_language", server_default=None)
    op.alter_column("users", "updated_at", server_default=None)
    for name, condition in _USERS_CHECKS.items():
        op.create_check_constraint(op.f(name), "users", condition)
    op.drop_index("ix_users_role", table_name="users")
    op.create_index(
        "ix_users_role",
        "users",
        ["role"],
        unique=False,
        postgresql_where=sa.text("role <> 'user'"),
    )
    op.create_index(
        "ix_users_deletion_due",
        "users",
        ["deletion_due_on"],
        unique=False,
        postgresql_where=sa.text("status = 'deletion_requested'"),
    )
    op.create_index(
        "ix_users_display_name_trgm",
        "users",
        ["display_name"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"display_name": "gin_trgm_ops"},
    )


def _user_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["user_id"], ["users.id"], name=op.f(f"fk_{table}_user_id_users")
    )


def _create_tables() -> None:
    op.create_table(
        "user_account_holds",
        sa.Column("hold_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("source_ref", sa.Uuid(), nullable=True),
        sa.Column("reason_code", sa.String(length=40), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_cause", sa.String(length=20), nullable=True),
        sa.CheckConstraint(
            "kind IN ('suspension', 'ban', 'deletion', 'age_check', 'merge')",
            name=op.f("ck_user_account_holds_kind"),
        ),
        sa.CheckConstraint(
            "source IN ('reports_action', 'user', 'staff', 'c1_withdrawal', 'age_check', 'merge')",
            name=op.f("ck_user_account_holds_source"),
        ),
        sa.CheckConstraint(
            "release_cause IN ('moderation_reverted', 'moderation_ended')",
            name=op.f("ck_user_account_holds_release_cause"),
        ),
        _user_fk("user_account_holds"),
        sa.PrimaryKeyConstraint("hold_id", name=op.f("pk_user_account_holds")),
    )
    op.create_index(
        "ix_account_holds_active",
        "user_account_holds",
        ["user_id"],
        unique=False,
        postgresql_where=sa.text("released_at IS NULL"),
    )
    op.create_index(
        "uq_user_account_holds_kind_source_ref",
        "user_account_holds",
        ["kind", "source_ref"],
        unique=True,
        postgresql_where=sa.text("source_ref IS NOT NULL"),
    )
    op.create_table(
        "user_consent_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("consent_type", sa.String(length=2), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("documents", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("method", sa.String(length=12), nullable=False),
        sa.Column("reset_notice_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "consent_type IN ('c1', 'c2', 'c5')", name=op.f("ck_user_consent_records_consent_type")
        ),
        sa.CheckConstraint(
            "method IN ('registration', 'settings', 'push_link', 're_consent', 'text_changed', "
            "'deletion')",
            name=op.f("ck_user_consent_records_method"),
        ),
        _user_fk("user_consent_records"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_consent_records")),
    )
    op.create_index(
        "ix_user_consent_records_current",
        "user_consent_records",
        ["user_id", "consent_type", sa.text("recorded_at DESC")],
        unique=False,
    )
    op.create_table(
        "user_acknowledgments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(length=11), nullable=False),
        sa.Column("documents", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("documents_key", sa.String(length=200), nullable=False),
        sa.Column(
            "accepted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "type IN ('participant', 'organizer')", name=op.f("ck_user_acknowledgments_type")
        ),
        _user_fk("user_acknowledgments"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_acknowledgments")),
        sa.UniqueConstraint(
            "user_id", "type", "documents_key", name="uq_user_acknowledgments_version"
        ),
    )
    op.create_table(
        "user_identity_flags",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("identity_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("flagged_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_date_of_birth", sa.Date(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "reason IN ('under_age_registration', 'suspected_minor')",
            name=op.f("ck_user_identity_flags_reason"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_identity_flags")),
    )
    op.create_index(
        "ix_user_identity_flags_hash_until",
        "user_identity_flags",
        ["identity_hash", "flagged_until"],
        unique=False,
    )
    op.create_table(
        "user_age_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("flag_id", sa.Uuid(), nullable=False),
        sa.Column("identity_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("attempted_date_of_birth", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decision_note", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'refused', 'allowed')", name=op.f("ck_user_age_reviews_status")
        ),
        sa.ForeignKeyConstraint(
            ["flag_id"],
            ["user_identity_flags.id"],
            name=op.f("fk_user_age_reviews_flag_id_user_identity_flags"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_age_reviews")),
    )
    op.create_table(
        "user_deletions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=5), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sign_in_blocked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("held_scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint("source IN ('user', 'staff')", name=op.f("ck_user_deletions_source")),
        sa.CheckConstraint(
            "reason IN ('user_request', 'consent_withdrawn', 'data_subject_request', 'under_age')",
            name=op.f("ck_user_deletions_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'sign_in_blocked', 'completed', 'partially_held')",
            name=op.f("ck_user_deletions_status"),
        ),
        _user_fk("user_deletions"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_deletions")),
    )
    op.create_index(
        "uq_user_deletions_open_user",
        "user_deletions",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'completed'"),
    )
    op.create_table(
        "user_legal_holds",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("placed_by", sa.Uuid(), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_by", sa.Uuid(), nullable=True),
        sa.Column("scope", sa.String(length=100), nullable=False),
        sa.Column("held_module", sa.String(length=30), nullable=False),
        sa.Column("held_object_type", sa.String(length=30), nullable=False),
        sa.Column(
            "held_object_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        _user_fk("user_legal_holds"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_legal_holds")),
    )
    op.create_table(
        "user_data_exports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=5), nullable=False),
        sa.Column("status", sa.String(length=9), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("link_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("object_key", sa.String(length=512), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("source IN ('user', 'staff')", name=op.f("ck_user_data_exports_source")),
        sa.CheckConstraint(
            "status IN ('preparing', 'ready', 'expired')", name=op.f("ck_user_data_exports_status")
        ),
        _user_fk("user_data_exports"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_data_exports")),
    )
    op.create_index(
        "ix_user_data_exports_user_requested",
        "user_data_exports",
        ["user_id", sa.text("requested_at DESC")],
        unique=False,
    )


def _migrate_template_rows(now: datetime) -> None:
    parameters = {
        "now": now,
        "due_on": _deletion_due_on(now),
        "reason_code": MIGRATION_REASON_CODE,
    }
    op.execute(
        """
        UPDATE users
        SET display_name = NULLIF(btrim(left(btrim(profile.full_name), 40)), '')
        FROM user_profiles AS profile
        WHERE profile.user_id = users.id
        """
    )
    op.execute(
        """
        UPDATE users
        SET interface_language = CASE
                WHEN preferences.language IN ('ru', 'kk', 'en') THEN preferences.language
                ELSE 'system'
            END,
            effective_language = CASE
                WHEN preferences.language IN ('ru', 'kk', 'en') THEN preferences.language
                ELSE 'ru'
            END
        FROM user_preferences AS preferences
        WHERE preferences.user_id = users.id
        """
    )
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            INSERT INTO user_account_holds
                (hold_id, user_id, kind, source, reason_code, starts_at, created_at)
            SELECT gen_random_uuid(), id, 'ban', 'staff', :reason_code, :now, :now
            FROM users
            WHERE status = 'banned'
            """
        ),
        parameters,
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO user_deletions
                (id, user_id, source, reason, requested_at, verified_at, sign_in_blocked_at,
                 due_on, status)
            SELECT gen_random_uuid(), id, 'user', 'user_request', :now, :now, :now,
                   :due_on, 'sign_in_blocked'
            FROM users
            WHERE status = 'deletion_requested'
            """
        ),
        parameters,
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO user_account_holds
                (hold_id, user_id, kind, source, source_ref, starts_at, created_at)
            SELECT gen_random_uuid(), deletion.user_id, 'deletion', 'user', deletion.id,
                   :now, :now
            FROM user_deletions AS deletion
            """
        ),
        parameters,
    )
    bind.execute(
        sa.text(
            """
            UPDATE users
            SET deletion_requested_at = :now, deletion_due_on = :due_on
            WHERE status = 'deletion_requested'
            """
        ),
        parameters,
    )
    bind.execute(sa.text("UPDATE users SET deleted_at = :now WHERE status = 'deleted'"), parameters)


def _recompute_derived_status() -> None:
    op.execute(
        """
        UPDATE users
        SET status = derived.status,
            status_until = derived.status_until,
            status_reason_code = derived.status_reason_code,
            status_case_id = derived.status_case_id
        FROM (
            SELECT account.id,
                   CASE
                       WHEN account.deleted_at IS NOT NULL THEN 'deleted'
                       ELSE COALESCE(deciding.status, 'active')
                   END AS status,
                   CASE WHEN account.deleted_at IS NOT NULL AND deciding.status IS DISTINCT
                        FROM 'deleted' THEN NULL ELSE deciding.ends_at END AS status_until,
                   CASE WHEN account.deleted_at IS NOT NULL AND deciding.status IS DISTINCT
                        FROM 'deleted' THEN NULL ELSE deciding.reason_code END
                       AS status_reason_code,
                   CASE WHEN account.deleted_at IS NOT NULL AND deciding.status IS DISTINCT
                        FROM 'deleted' THEN NULL ELSE deciding.case_id END AS status_case_id
            FROM users AS account
            LEFT JOIN LATERAL (
                SELECT CASE hold.kind
                           WHEN 'merge' THEN 'deleted'
                           WHEN 'deletion' THEN 'deletion_requested'
                           WHEN 'age_check' THEN 'deletion_requested'
                           WHEN 'ban' THEN 'banned'
                           ELSE 'suspended'
                       END AS status,
                       hold.ends_at,
                       hold.reason_code,
                       hold.case_id
                FROM user_account_holds AS hold
                WHERE hold.user_id = account.id
                  AND hold.released_at IS NULL
                  AND (hold.ends_at IS NULL OR hold.ends_at > now())
                ORDER BY CASE hold.kind
                             WHEN 'merge' THEN 4
                             WHEN 'deletion' THEN 3
                             WHEN 'age_check' THEN 3
                             WHEN 'ban' THEN 2
                             ELSE 1
                         END DESC,
                         hold.created_at DESC
                LIMIT 1
            ) AS deciding ON true
        ) AS derived
        WHERE derived.id = users.id
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP CONSTRAINT ck_users_app_profile")
    op.drop_index("ix_user_data_exports_user_requested", table_name="user_data_exports")
    op.drop_table("user_data_exports")
    op.drop_table("user_legal_holds")
    op.drop_index("uq_user_deletions_open_user", table_name="user_deletions")
    op.drop_table("user_deletions")
    op.drop_table("user_age_reviews")
    op.drop_index("ix_user_identity_flags_hash_until", table_name="user_identity_flags")
    op.drop_table("user_identity_flags")
    op.drop_table("user_acknowledgments")
    op.drop_index("ix_user_consent_records_current", table_name="user_consent_records")
    op.drop_table("user_consent_records")
    op.drop_index("uq_user_account_holds_kind_source_ref", table_name="user_account_holds")
    op.drop_index("ix_account_holds_active", table_name="user_account_holds")
    op.drop_table("user_account_holds")
    op.drop_index("ix_users_display_name_trgm", table_name="users")
    op.drop_index("ix_users_deletion_due", table_name="users")
    op.drop_index("ix_users_role", table_name="users")
    for name in _USERS_CHECKS:
        op.drop_constraint(op.f(name), "users", type_="check")
    for column in reversed(_NEW_USERS_COLUMNS):
        op.drop_column("users", column)
    op.execute("UPDATE users SET status = 'blocked' WHERE status IN ('banned', 'suspended')")
    op.execute("UPDATE users SET role = 'user' WHERE role IN ('support', 'moderator')")
    op.execute(
        "UPDATE users SET email = 'user-' || id::text || '@users.invalid' WHERE email IS NULL"
    )
    op.alter_column(
        "users",
        "status",
        existing_type=sa.String(length=20),
        type_=sa.String(length=32),
        existing_nullable=False,
        existing_server_default="active",
    )
    op.alter_column(
        "users",
        "role",
        existing_type=sa.String(length=16),
        type_=sa.String(length=32),
        existing_nullable=False,
        existing_server_default="user",
    )
    op.create_index(op.f("ix_users_role"), "users", ["role"], unique=False)
    op.alter_column("users", "email", existing_type=sa.String(length=320), nullable=False)
