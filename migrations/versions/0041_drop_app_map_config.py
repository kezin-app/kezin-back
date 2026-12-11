"""drop app_map_config

Founder decision of 2026-12-11: neither the app nor the web shows a map, so the tile
configuration of app_configs has no reader. The downgrade restores the table and its seed row,
not values staff saved.

Revision ID: 0041_drop_app_map_config
Revises: 0040_attendances_sweep_indexes
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041_drop_app_map_config"
down_revision: str | Sequence[str] | None = "0040_attendances_sweep_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("app_map_config")


def downgrade() -> None:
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
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_app_map_config_single_row")),
        sa.CheckConstraint("min_zoom BETWEEN 0 AND 22", name=op.f("ck_app_map_config_min_zoom")),
        sa.CheckConstraint("max_zoom BETWEEN 0 AND 22", name=op.f("ck_app_map_config_max_zoom")),
        sa.CheckConstraint("min_zoom <= max_zoom", name=op.f("ck_app_map_config_zoom_order")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_map_config")),
    )
    op.execute(
        "INSERT INTO app_map_config (id, tile_url_template, attribution_text, attribution_url, "
        "min_zoom, max_zoom, default_center_lat, default_center_lng) VALUES "
        "(1, 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', '© OpenStreetMap contributors', "
        "'https://www.openstreetmap.org/copyright', 0, 19, 43.236392, 76.945728)"
    )
