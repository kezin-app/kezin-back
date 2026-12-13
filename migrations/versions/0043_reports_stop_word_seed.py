"""reports seed stop words

Loads `seed/reports/stop_words.json` into `stop_word` (BRQ-04 R11; rule P19). `added_by_staff_id`
is the nil UUID, meaning "system seed". Ids are uuid5 of `kezin:reports:stop_word:<language>:<term>`.
A term staff already entered, active or archived, in any language is left as it is: matching does
not depend on the language, and an archived term must not come back. The downgrade deletes the
seeded rows that staff never changed.

Revision ID: 0043_reports_stop_word_seed
Revises: 0042_review_case_no_category
Create Date: 2026-12-13 12:00:00.000000
"""

import json
from collections.abc import Sequence
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op

revision: str = "0043_reports_stop_word_seed"
down_revision: str | Sequence[str] | None = "0042_review_case_no_category"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED_FILE = Path(__file__).resolve().parents[2] / "seed" / "reports" / "stop_words.json"
_SYSTEM_SEED = UUID(int=0)

# The file holds terms in their normalized form (`make seed-check`), so one value fills both columns.
_INSERT_WORD = sa.text(
    """
    INSERT INTO stop_word (id, term, normalized_term, language, severity, added_by_staff_id)
    SELECT :id, CAST(:term AS varchar), CAST(:term AS varchar), :language, :severity, :added_by
    WHERE NOT EXISTS (SELECT 1 FROM stop_word WHERE normalized_term = CAST(:term AS varchar))
    ON CONFLICT DO NOTHING
    """
)


def _words() -> list[dict[str, str]]:
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))


def _seed_id(language: str, term: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:reports:stop_word:{language}:{term}")


def upgrade() -> None:
    connection = op.get_bind()
    for word in _words():
        connection.execute(
            _INSERT_WORD,
            {
                "id": _seed_id(word["language"], word["term"]),
                "term": word["term"],
                "language": word["language"],
                "severity": word["severity"],
                "added_by": _SYSTEM_SEED,
            },
        )


def downgrade() -> None:
    ids = [_seed_id(word["language"], word["term"]) for word in _words()]
    op.get_bind().execute(
        sa.text("DELETE FROM stop_word WHERE id = ANY(:ids) AND updated_by_staff_id IS NULL"),
        {"ids": ids},
    )
