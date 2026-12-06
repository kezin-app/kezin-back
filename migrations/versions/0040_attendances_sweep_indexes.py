"""attendances sweep indexes

The sweep job's two queries (`list_author_record_due`, `list_evaluation_due`) filter on
`author_record_created_at` / `evaluated_at` and `cancelled_at`, not on `recording_status`, so the
`(recording_status, end_at)` index barely helps. Two partial indexes cover only the rows still
waiting for a run.

Revision ID: 0040_attendances_sweep_indexes
Revises: 0039_incidents_schema
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0040_attendances_sweep_indexes"
down_revision: str | Sequence[str] | None = "0039_incidents_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_attendance_event_states_author_due",
        "attendance_event_states",
        ["start_at"],
        unique=False,
        postgresql_where="author_record_created_at IS NULL AND cancelled_at IS NULL",
    )
    op.create_index(
        "ix_attendance_event_states_evaluation_due",
        "attendance_event_states",
        ["end_at"],
        unique=False,
        postgresql_where="evaluated_at IS NULL AND cancelled_at IS NULL",
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_event_states_evaluation_due", table_name="attendance_event_states")
    op.drop_index("ix_attendance_event_states_author_due", table_name="attendance_event_states")
