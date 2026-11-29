"""catalogs seed categories

Loads `seed/catalogs/categories.json` into `catalog_categories` (D-E4-2). The file is empty until
the product owner supplies the categories (Q-E4-1), so today the revision inserts nothing. Ids
are uuid5 of `kezin:catalogs:category:<slug>` (D-E4-1); rows are keyed by slug and inserted with
`ON CONFLICT DO NOTHING`. The downgrade deletes the rows of the file by slug.

Revision ID: 0016_catalogs_seed_categories
Revises: 0015_catalogs_seed_city
Create Date: 2026-11-29 10:10:00.000000
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op

revision: str = "0016_catalogs_seed_categories"
down_revision: str | Sequence[str] | None = "0015_catalogs_seed_city"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED_FILE = Path(__file__).resolve().parents[2] / "seed" / "catalogs" / "categories.json"

_INSERT_CATEGORY = sa.text(
    """
    INSERT INTO catalog_categories (id, slug, name_ru, name_kk, name_en, position, state)
    VALUES (:id, :slug, :name_ru, :name_kk, :name_en, :position, 'active')
    ON CONFLICT DO NOTHING
    """
)


def _seed_id(slug: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:catalogs:category:{slug}")


def _categories() -> list[dict[str, Any]]:
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))


def upgrade() -> None:
    connection = op.get_bind()
    for category in _categories():
        connection.execute(
            _INSERT_CATEGORY,
            {
                "id": _seed_id(category["slug"]),
                "slug": category["slug"],
                "name_ru": category["names"]["ru"],
                "name_kk": category["names"]["kk"],
                "name_en": category["names"]["en"],
                "position": category["position"],
            },
        )


def downgrade() -> None:
    slugs = [category["slug"] for category in _categories()]
    if slugs:
        op.get_bind().execute(
            sa.text("DELETE FROM catalog_categories WHERE slug = ANY(:slugs)"),
            {"slugs": slugs},
        )
