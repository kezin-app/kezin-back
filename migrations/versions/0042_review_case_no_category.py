"""event review cases carry no category

Founder decision of 2026-12-13: a pre-publication or post-publication review is not a report, so
it has no BRQ-11 R1 category (it was stored as R10, the participant no-show pattern). The column
becomes nullable for `event_review` only and the existing rows are cleared. The downgrade puts
R10 back.

Revision ID: 0042_review_case_no_category
Revises: 0041_drop_app_map_config
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042_review_case_no_category"
down_revision: str | Sequence[str] | None = "0041_drop_app_map_config"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT = "ck_report_case_category_required"


def upgrade() -> None:
    op.alter_column("report_case", "category", existing_type=sa.String(3), nullable=True)
    op.execute("UPDATE report_case SET category = NULL WHERE kind = 'event_review'")
    op.create_check_constraint(
        op.f(_CONSTRAINT), "report_case", "category IS NOT NULL OR kind = 'event_review'"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(_CONSTRAINT), "report_case", type_="check")
    op.execute("UPDATE report_case SET category = 'r10' WHERE category IS NULL")
    op.alter_column("report_case", "category", existing_type=sa.String(3), nullable=False)
