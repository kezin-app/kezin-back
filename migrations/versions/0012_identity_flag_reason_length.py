"""identity flag reason length

`user_identity_flags.reason` was `varchar(20)`, which cannot hold its own enum value
`under_age_registration` (22 characters). The column becomes `varchar(22)` (users.md §2.4
amendment, story 3-3).

The downgrade fails while a row holds `under_age_registration`.

Revision ID: 0012_identity_flag_reason_length
Revises: 0011_account_hold_merge_unique
Create Date: 2026-11-27 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_identity_flag_reason_length"
down_revision: str | Sequence[str] | None = "0011_account_hold_merge_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "user_identity_flags"


def upgrade() -> None:
    op.alter_column(
        _TABLE,
        "reason",
        existing_type=sa.String(length=20),
        type_=sa.String(length=22),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        _TABLE,
        "reason",
        existing_type=sa.String(length=22),
        type_=sa.String(length=20),
        existing_nullable=False,
    )
