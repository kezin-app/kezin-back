"""My requests rows keep the target type and category of a report

BRQ-11 S2 step 1 lists the target and the category of a report in My requests. The projection
stores both from `reports.case.created`; rows projected before this revision are filled from
their case. The category is localized when the row is read.

Revision ID: 0043_requests_report_target
Revises: 0042_review_case_no_category
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0043_requests_report_target"
down_revision: str | Sequence[str] | None = "0042_review_case_no_category"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("requests", sa.Column("report_target_type", sa.String(20), nullable=True))
    op.add_column("requests", sa.Column("report_category", sa.String(3), nullable=True))
    op.execute(
        "UPDATE requests SET report_target_type = report_case.target_type, "
        "report_category = report_case.category "
        "FROM report_case WHERE requests.case_id = report_case.id AND requests.type = 'report'"
    )


def downgrade() -> None:
    op.drop_column("requests", "report_category")
    op.drop_column("requests", "report_target_type")
