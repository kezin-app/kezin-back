"""catalogs schema

The catalogs contract tables (catalogs.md §2): `catalog_categories`, `catalog_cities` and
`catalog_districts`, with slug, state and name checks, the partial unique `is_default`, the GiST
index on the district boundary and the list indexes. Rows come from the two data revisions that
follow. The downgrade drops the three tables.

Revision ID: 0014_catalogs_schema
Revises: 0013_users_template_retirement
Create Date: 2026-11-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geography

revision: str = "0014_catalogs_schema"
down_revision: str | Sequence[str] | None = "0013_users_template_retirement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SLUG_CHECK = "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'"
STATE_CHECK = "state IN ('active', 'archived')"
NAMES_CHECK = "name_ru <> '' AND name_kk <> '' AND name_en <> ''"


def _common_columns() -> list[sa.Column]:
    return [
        sa.Column("name_ru", sa.String(length=80), nullable=False),
        sa.Column("name_kk", sa.String(length=80), nullable=False),
        sa.Column("name_en", sa.String(length=80), nullable=False),
    ]


def _tail_columns() -> list[sa.Column]:
    return [
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="active", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "catalog_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        *_common_columns(),
        *_tail_columns(),
        sa.CheckConstraint(SLUG_CHECK, name=op.f("ck_catalog_categories_slug")),
        sa.CheckConstraint(STATE_CHECK, name=op.f("ck_catalog_categories_state")),
        sa.CheckConstraint(NAMES_CHECK, name=op.f("ck_catalog_categories_names")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_catalog_categories")),
        sa.UniqueConstraint("slug", name=op.f("uq_catalog_categories_slug")),
    )
    op.create_index(
        "ix_catalog_categories_state_position", "catalog_categories", ["state", "position"]
    )

    op.create_table(
        "catalog_cities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        *_common_columns(),
        sa.Column(
            "center",
            Geography(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column(
            "bbox",
            Geography(geometry_type="POLYGON", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        *_tail_columns(),
        sa.CheckConstraint(SLUG_CHECK, name=op.f("ck_catalog_cities_slug")),
        sa.CheckConstraint(STATE_CHECK, name=op.f("ck_catalog_cities_state")),
        sa.CheckConstraint(NAMES_CHECK, name=op.f("ck_catalog_cities_names")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_catalog_cities")),
        sa.UniqueConstraint("slug", name=op.f("uq_catalog_cities_slug")),
    )
    op.create_index(
        "uq_catalog_cities_is_default",
        "catalog_cities",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_index("ix_catalog_cities_state_position", "catalog_cities", ["state", "position"])

    op.create_table(
        "catalog_districts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("city_id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        *_common_columns(),
        sa.Column(
            "boundary",
            Geography(geometry_type="MULTIPOLYGON", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column(
            "center",
            Geography(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        *_tail_columns(),
        sa.CheckConstraint(SLUG_CHECK, name=op.f("ck_catalog_districts_slug")),
        sa.CheckConstraint(STATE_CHECK, name=op.f("ck_catalog_districts_state")),
        sa.CheckConstraint(NAMES_CHECK, name=op.f("ck_catalog_districts_names")),
        sa.ForeignKeyConstraint(
            ["city_id"],
            ["catalog_cities.id"],
            name=op.f("fk_catalog_districts_city_id_catalog_cities"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_catalog_districts")),
        sa.UniqueConstraint("city_id", "slug", name="uq_catalog_districts_city_id_slug"),
    )
    op.create_index(
        "ix_catalog_districts_boundary", "catalog_districts", ["boundary"], postgresql_using="gist"
    )
    op.create_index("ix_catalog_districts_city_id_state", "catalog_districts", ["city_id", "state"])


def downgrade() -> None:
    op.drop_table("catalog_districts")
    op.drop_table("catalog_cities")
    op.drop_table("catalog_categories")
