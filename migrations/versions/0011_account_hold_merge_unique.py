"""account hold merge uniqueness

Several provisional accounts may merge into the same account, so a `merge` hold (whose
`source_ref` is the merged-into user id) leaves `uq_user_account_holds_kind_source_ref`, and
each account gets at most one `merge` hold instead (users.md §2.1a amendment, story 3-2).

The downgrade restores the original index; it fails if two `merge` holds share a `source_ref`.

Revision ID: 0011_account_hold_merge_unique
Revises: 0010_users_schema
Create Date: 2026-11-26 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_account_hold_merge_unique"
down_revision: str | Sequence[str] | None = "0010_users_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "user_account_holds"
_KIND_SOURCE_REF = "uq_user_account_holds_kind_source_ref"
_MERGE_USER = "uq_user_account_holds_merge_user"


def upgrade() -> None:
    op.drop_index(_KIND_SOURCE_REF, table_name=_TABLE)
    op.create_index(
        _KIND_SOURCE_REF,
        _TABLE,
        ["kind", "source_ref"],
        unique=True,
        postgresql_where=sa.text("source_ref IS NOT NULL AND kind <> 'merge'"),
    )
    op.create_index(
        _MERGE_USER,
        _TABLE,
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'merge'"),
    )


def downgrade() -> None:
    op.drop_index(_MERGE_USER, table_name=_TABLE)
    op.drop_index(_KIND_SOURCE_REF, table_name=_TABLE)
    op.create_index(
        _KIND_SOURCE_REF,
        _TABLE,
        ["kind", "source_ref"],
        unique=True,
        postgresql_where=sa.text("source_ref IS NOT NULL"),
    )
