"""app_configs schema

Story 5-1 of the app_configs epic: the five configuration tables of app_configs.md §2 and
contract amendment CA-1 (`app_maintenance_window`). `updated_by` has no foreign key (staff ids
belong to users).

Revision ID: 0017_app_configs_schema
Revises: 0016_catalogs_seed_categories
Create Date: 2026-11-29 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_app_configs_schema"
down_revision: str | Sequence[str] | None = "0016_catalogs_seed_categories"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEMVER = "'^[0-9]+\\.[0-9]+\\.[0-9]+$'"


def _updated_columns() -> list[sa.Column]:
    return [
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "app_versions",
        sa.Column("platform", sa.String(length=8), nullable=False),
        sa.Column("latest_version", sa.String(length=20), nullable=False),
        sa.Column("minimum_version", sa.String(length=20), nullable=False),
        sa.Column("store_url", sa.String(length=500), nullable=True),
        *_updated_columns(),
        sa.CheckConstraint(
            "platform IN ('ios', 'android', 'web')", name=op.f("ck_app_versions_platform")
        ),
        sa.CheckConstraint(
            f"latest_version ~ {_SEMVER}", name=op.f("ck_app_versions_latest_version")
        ),
        sa.CheckConstraint(
            f"minimum_version ~ {_SEMVER}", name=op.f("ck_app_versions_minimum_version")
        ),
        sa.PrimaryKeyConstraint("platform", name=op.f("pk_app_versions")),
    )
    op.create_table(
        "app_map_config",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("tile_url_template", sa.String(length=500), nullable=False),
        sa.Column("attribution_text", sa.String(length=200), nullable=False),
        sa.Column("attribution_url", sa.String(length=500), nullable=False),
        sa.Column("min_zoom", sa.SmallInteger(), nullable=False),
        sa.Column("max_zoom", sa.SmallInteger(), nullable=False),
        sa.Column("default_center_lat", sa.Numeric(9, 6), nullable=False),
        sa.Column("default_center_lng", sa.Numeric(9, 6), nullable=False),
        *_updated_columns(),
        sa.CheckConstraint("id = 1", name=op.f("ck_app_map_config_single_row")),
        sa.CheckConstraint("min_zoom BETWEEN 0 AND 22", name=op.f("ck_app_map_config_min_zoom")),
        sa.CheckConstraint("max_zoom BETWEEN 0 AND 22", name=op.f("ck_app_map_config_max_zoom")),
        sa.CheckConstraint("min_zoom <= max_zoom", name=op.f("ck_app_map_config_zoom_order")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_map_config")),
    )
    op.create_table(
        "app_parameters",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("value_type", sa.String(length=4), nullable=False),
        sa.Column("bool_value", sa.Boolean(), nullable=True),
        sa.Column("int_value", sa.Integer(), nullable=True),
        sa.Column("description", sa.String(length=300), nullable=False),
        *_updated_columns(),
        sa.CheckConstraint(
            "value_type IN ('bool', 'int')", name=op.f("ck_app_parameters_value_type")
        ),
        sa.CheckConstraint(
            "(value_type = 'bool' AND bool_value IS NOT NULL AND int_value IS NULL) OR "
            "(value_type = 'int' AND int_value IS NOT NULL AND bool_value IS NULL)",
            name=op.f("ck_app_parameters_value_matches_type"),
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_app_parameters")),
    )
    op.create_table(
        "app_working_calendar",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("is_working_day", sa.Boolean(), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        *_updated_columns(),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_app_working_calendar")),
    )
    op.create_table(
        "app_maintenance_window",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        *_updated_columns(),
        sa.CheckConstraint("id = 1", name=op.f("ck_app_maintenance_window_single_row")),
        sa.CheckConstraint(
            "(starts_at IS NULL AND ends_at IS NULL) OR "
            "(starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at)",
            name=op.f("ck_app_maintenance_window_window_bounds"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_maintenance_window")),
    )


def downgrade() -> None:
    op.drop_table("app_maintenance_window")
    op.drop_table("app_working_calendar")
    op.drop_table("app_parameters")
    op.drop_table("app_map_config")
    op.drop_table("app_versions")
