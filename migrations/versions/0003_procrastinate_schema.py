"""procrastinate schema

The job queue schema of procrastinate 3.12.0, executed from the copy of the package's shipped
`schema.sql` in `migrations/sql/` (AD-5). Nothing applies this schema at runtime.

Revision ID: 0003_procrastinate_schema
Revises: 0002_idempotency_keys
Create Date: 2026-11-24 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.third_party import (
    PROCRASTINATE_OBJECT_PREFIX,
    PROCRASTINATE_TABLES,
    procrastinate_schema_statements,
)

revision: str = "0003_procrastinate_schema"
down_revision: str | Sequence[str] | None = "0002_idempotency_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DROP_FUNCTIONS = f"""
DO $$
DECLARE
    routine record;
BEGIN
    FOR routine IN
        SELECT procedure.oid::regprocedure AS signature
        FROM pg_proc AS procedure
        JOIN pg_namespace AS namespace ON namespace.oid = procedure.pronamespace
        WHERE namespace.nspname = current_schema()
          AND left(procedure.proname, {len(PROCRASTINATE_OBJECT_PREFIX)})
              = '{PROCRASTINATE_OBJECT_PREFIX}'
    LOOP
        EXECUTE 'DROP FUNCTION ' || routine.signature || ' CASCADE';
    END LOOP;
END;
$$
"""

# Run after the tables and functions are gone: what is left under the prefix are the enums and
# the composite type of the schema.
_DROP_TYPES = f"""
DO $$
DECLARE
    custom_type record;
BEGIN
    FOR custom_type IN
        SELECT format('%I.%I', namespace.nspname, declared.typname) AS name
        FROM pg_type AS declared
        JOIN pg_namespace AS namespace ON namespace.oid = declared.typnamespace
        WHERE namespace.nspname = current_schema()
          AND declared.typtype IN ('e', 'c')
          AND left(declared.typname, {len(PROCRASTINATE_OBJECT_PREFIX)})
              = '{PROCRASTINATE_OBJECT_PREFIX}'
    LOOP
        EXECUTE 'DROP TYPE IF EXISTS ' || custom_type.name || ' CASCADE';
    END LOOP;
END;
$$
"""


def _literal(statement: str) -> sa.TextClause:
    return sa.text(statement.replace(":", r"\:"))


def upgrade() -> None:
    for statement in procrastinate_schema_statements():
        op.execute(_literal(statement))


def downgrade() -> None:
    for table in sorted(PROCRASTINATE_TABLES):
        op.execute(_literal(f'DROP TABLE IF EXISTS "{table}" CASCADE'))
    op.execute(_literal(_DROP_FUNCTIONS))
    op.execute(_literal(_DROP_TYPES))
