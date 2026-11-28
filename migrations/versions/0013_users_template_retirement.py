"""users template retirement

Story 3-11 of the users epic. A role-`user` row that still fails `ck_users_app_profile` (no
display name, date of birth or city: a template row nobody completed) becomes an erased
tombstone: `deleted_at` is set, status is `deleted` without any hold, the personal fields are
cleared, the deletion dates are cleared, `authorization_version` is bumped, their live
sessions are revoked, their identities are deleted and their open `user_deletions` rows are
completed. Alembic runs the revision in one transaction. The check is then validated, and the template
`email` and `is_verified` columns and the `user_profiles` and `user_preferences` tables are
dropped. Staff rows (any role other than `user`) and complete accounts only lose the columns.

Migrations are outside `app/`, so writing `status = 'deleted'` here does not touch the rule
that only the hold operations write the status.

The downgrade is not supported: the dropped template data cannot be rebuilt, and the revision
says so by failing.

Revision ID: 0013_users_template_retirement
Revises: 0012_identity_flag_reason_length
Create Date: 2026-11-28 10:00:00.000000
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0013_users_template_retirement"
down_revision: str | Sequence[str] | None = "0012_identity_flag_reason_length"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TOMBSTONE_FILTER = """
    role = 'user'
    AND status <> 'deleted'
    AND NOT (display_name IS NOT NULL AND date_of_birth IS NOT NULL AND city_id IS NOT NULL)
"""

logger = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    # Alembic runs this revision inside one transaction (migrations/env.py wraps
    # `context.run_migrations()` in `context.begin_transaction()`, and PostgreSQL DDL is
    # transactional), so a failed assertion or VALIDATE rolls everything back.
    bind = op.get_bind()
    now = datetime.now(UTC)
    tombstoned = [
        row[0]
        for row in bind.execute(
            sa.text(
                f"""
                UPDATE users
                SET deleted_at = :now,
                    status = 'deleted',
                    status_until = NULL,
                    status_reason_code = NULL,
                    status_case_id = NULL,
                    display_name = NULL,
                    date_of_birth = NULL,
                    gender = NULL,
                    city_id = NULL,
                    interest_ids = '{{}}',
                    spoken_languages = '{{}}',
                    avatar_media_id = NULL,
                    cover_media_id = NULL,
                    deletion_requested_at = NULL,
                    deletion_due_on = NULL,
                    authorization_version = authorization_version + 1,
                    updated_at = :now
                WHERE {_TOMBSTONE_FILTER}
                RETURNING id
                """
            ),
            {"now": now},
        )
    ]
    if tombstoned:
        parameters = {"ids": tombstoned, "now": now}
        bind.execute(
            sa.text(
                "UPDATE auth_sessions SET revoked_at = :now, revoke_reason = 'account_status' "
                "WHERE user_id = ANY(:ids) AND revoked_at IS NULL"
            ),
            parameters,
        )
        bind.execute(sa.text("DELETE FROM auth_identities WHERE user_id = ANY(:ids)"), parameters)
        bind.execute(
            sa.text(
                "UPDATE user_deletions SET status = 'completed', completed_at = :now "
                "WHERE user_id = ANY(:ids) AND status <> 'completed'"
            ),
            parameters,
        )
    logger.info("users template retirement: tombstoned %d template rows", len(tombstoned))
    remaining = bind.execute(
        sa.text(f"SELECT count(*) FROM users WHERE {_TOMBSTONE_FILTER}")
    ).scalar_one()
    if remaining:
        raise RuntimeError(
            f"{remaining} role-user rows still violate ck_users_app_profile after the tombstone "
            "step; the migration is aborted."
        )
    op.execute("ALTER TABLE users VALIDATE CONSTRAINT ck_users_app_profile")
    op.drop_table("user_preferences")
    op.drop_table("user_profiles")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_column("users", "email")
    op.drop_column("users", "is_verified")


def downgrade() -> None:
    raise RuntimeError(
        "0013_users_template_retirement cannot be downgraded: it erased the template users "
        "and dropped email, is_verified, user_profiles and user_preferences. "
        "Restore the database from a backup instead."
    )
