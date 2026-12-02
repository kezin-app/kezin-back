"""places schema

The places contract schema (places.md §2): `places`, `place_hours_exceptions`, `place_photos` and
`place_categories`. Enums are CHECK constraints, every CHECK is created valid on the empty tables
(never `NOT VALID`), and there is no cross-module foreign key: `city_id`, `district_id`,
`category_id`, `media_id`, `created_by` and `updated_by` belong to catalogs, media and users.
`search_text` is a stored generated column behind a `pg_trgm` GIN index. `postgis` and `pg_trgm`
exist since revisions 0001 and 0010; the statements below keep the revision self-contained.

The downgrade drops the four tables.

Revision ID: 0028_places_schema
Revises: 0027_users_data_subject_requests
Create Date: 2026-12-01 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geography
from sqlalchemy.dialects import postgresql

revision: str = "0028_places_schema"
down_revision: str | Sequence[str] | None = "0027_users_data_subject_requests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SUBTYPE_LIST = (
    "('mountain', 'trail', 'park', 'lake', 'cafe', 'anticafe', 'sports_hall', 'studio', 'other')"
)
SEASON_BOUND = "'^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    _create_places()
    _create_place_hours_exceptions()
    _create_place_photos()
    _create_place_categories()


def downgrade() -> None:
    op.drop_table("place_categories")
    op.drop_table("place_photos")
    op.drop_table("place_hours_exceptions")
    op.drop_table("places")


def _jsonb(name: str, *, nullable: bool = True) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=nullable)


def _create_places() -> None:
    op.create_table(
        "places",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("city_id", sa.Uuid(), nullable=False),
        sa.Column("district_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("subtype", sa.String(length=24), nullable=False),
        sa.Column("name_ru", sa.String(length=120), nullable=False),
        sa.Column("name_kk", sa.String(length=120), nullable=False),
        sa.Column("name_en", sa.String(length=120), nullable=False),
        _jsonb("short_description"),
        _jsonb("description"),
        sa.Column("address", sa.String(length=300), nullable=False),
        sa.Column(
            "point",
            Geography(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        _jsonb("opening_hours"),
        _jsonb("access_season_text"),
        sa.Column("access_season_start", sa.String(length=5), nullable=True),
        sa.Column("access_season_end", sa.String(length=5), nullable=True),
        _jsonb("access_entry_text"),
        sa.Column(
            "access_pass_required", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        _jsonb("how_to_get"),
        _jsonb("tips"),
        sa.Column("checked_at", sa.Date(), nullable=True),
        sa.Column(
            "state", sa.String(length=16), server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "search_text",
            sa.Text(),
            sa.Computed("lower(name_ru || ' ' || name_kk || ' ' || name_en)", persisted=True),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('nature', 'venue')", name=op.f("ck_places_kind")),
        sa.CheckConstraint(f"subtype IN {SUBTYPE_LIST}", name=op.f("ck_places_subtype")),
        sa.CheckConstraint("state IN ('active', 'archived')", name=op.f("ck_places_state")),
        sa.CheckConstraint(
            f"access_season_start ~ {SEASON_BOUND}", name=op.f("ck_places_access_season_start")
        ),
        sa.CheckConstraint(
            f"access_season_end ~ {SEASON_BOUND}", name=op.f("ck_places_access_season_end")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_places")),
    )
    op.create_index("ix_places_city_state_kind", "places", ["city_id", "state", "kind"])
    op.create_index("ix_places_point", "places", ["point"], postgresql_using="gist")
    op.create_index(
        "ix_places_search_text_trgm",
        "places",
        ["search_text"],
        postgresql_using="gin",
        postgresql_ops={"search_text": "gin_trgm_ops"},
    )
    op.create_index("ix_places_state_checked_at", "places", ["state", "checked_at"])


def _create_place_hours_exceptions() -> None:
    op.create_table(
        "place_hours_exceptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("place_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("is_closed", sa.Boolean(), nullable=False),
        _jsonb("intervals", nullable=False),
        _jsonb("note"),
        sa.ForeignKeyConstraint(
            ["place_id"],
            ["places.id"],
            name=op.f("fk_place_hours_exceptions_place_id_places"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_place_hours_exceptions")),
        sa.UniqueConstraint("place_id", "date", name=op.f("uq_place_hours_exceptions_place_id")),
    )


def _create_place_photos() -> None:
    op.create_table(
        "place_photos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("place_id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        _jsonb("alt_text", nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("position BETWEEN 0 AND 9", name=op.f("ck_place_photos_position")),
        sa.ForeignKeyConstraint(
            ["place_id"],
            ["places.id"],
            name=op.f("fk_place_photos_place_id_places"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_place_photos")),
        sa.UniqueConstraint("place_id", "position", name=op.f("uq_place_photos_place_id")),
    )


def _create_place_categories() -> None:
    op.create_table(
        "place_categories",
        sa.Column("place_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["place_id"],
            ["places.id"],
            name=op.f("fk_place_categories_place_id_places"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("place_id", "category_id", name=op.f("pk_place_categories")),
    )
