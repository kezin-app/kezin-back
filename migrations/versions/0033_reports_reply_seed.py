"""reports seed reply templates

Loads `seed/reports/reply_templates.json` into `report_reply_template` (D-E10-5): one active
version-1 template per purpose and outcome. Ids are uuid5 of `kezin:reports:reply_template:<code>:<version>`;
rows are inserted with `ON CONFLICT DO NOTHING`. The downgrade deletes the seeded rows that no case uses.

Revision ID: 0033_reports_reply_seed
Revises: 0032_participations_schema
Create Date: 2026-12-02 10:00:00.000000
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0033_reports_reply_seed"
down_revision: str | Sequence[str] | None = "0032_participations_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED_FILE = Path(__file__).resolve().parents[2] / "seed" / "reports" / "reply_templates.json"

_INSERT_TEMPLATE = sa.text(
    """
    INSERT INTO report_reply_template (id, code, version, purpose, outcome, texts, is_active)
    VALUES (:id, :code, :version, :purpose, :outcome, :texts, true)
    ON CONFLICT DO NOTHING
    """
).bindparams(sa.bindparam("texts", type_=JSONB))


def _seed_id(code: str, version: int) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:reports:reply_template:{code}:{version}")


def _templates() -> list[dict[str, Any]]:
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))


def upgrade() -> None:
    connection = op.get_bind()
    for template in _templates():
        connection.execute(
            _INSERT_TEMPLATE,
            {
                "id": _seed_id(template["code"], template["version"]),
                "code": template["code"],
                "version": template["version"],
                "purpose": template["purpose"],
                "outcome": template["outcome"],
                "texts": template["texts"],
            },
        )


def downgrade() -> None:
    ids = [_seed_id(template["code"], template["version"]) for template in _templates()]
    op.get_bind().execute(
        sa.text(
            "DELETE FROM report_reply_template WHERE id = ANY(:ids) "
            "AND NOT EXISTS (SELECT 1 FROM report_case WHERE reply_template_id = report_reply_template.id)"
        ),
        {"ids": ids},
    )
