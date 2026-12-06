"""app_configs seed

Story 5-1: first-day configuration rows. Three version rows (latest 1.0.0, minimum 0.0.0, no store URL: staff set
both before the first store release), the OpenStreetMap development tile row, the pilot
pre-review parameter, the empty maintenance row and the fixed-date holidays of 2026 and 2027
from `seed/app_configs/working_calendar.json`. Idempotent (`ON CONFLICT DO NOTHING`).

Revision ID: 0018_app_configs_seed
Revises: 0017_app_configs_schema
Create Date: 2026-11-29 12:01:00.000000
"""

import json
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import insert

revision: str = "0018_app_configs_seed"
down_revision: str | Sequence[str] | None = "0017_app_configs_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CALENDAR_FILE = (
    Path(__file__).resolve().parents[2] / "seed" / "app_configs" / "working_calendar.json"
)

_versions = sa.table(
    "app_versions",
    sa.column("platform"),
    sa.column("latest_version"),
    sa.column("minimum_version"),
)
_map = sa.table(
    "app_map_config",
    sa.column("id"),
    sa.column("tile_url_template"),
    sa.column("attribution_text"),
    sa.column("attribution_url"),
    sa.column("min_zoom"),
    sa.column("max_zoom"),
    sa.column("default_center_lat"),
    sa.column("default_center_lng"),
)
_parameters = sa.table(
    "app_parameters",
    sa.column("key"),
    sa.column("value_type"),
    sa.column("bool_value"),
    sa.column("description"),
)
_maintenance = sa.table("app_maintenance_window", sa.column("id"))
_calendar = sa.table(
    "app_working_calendar",
    sa.column("day"),
    sa.column("is_working_day"),
    sa.column("note"),
)


def _insert_ignoring_conflicts(table: sa.TableClause, rows: list[dict[str, object]]) -> None:
    if rows:
        op.get_bind().execute(insert(table).values(rows).on_conflict_do_nothing())


def upgrade() -> None:
    _insert_ignoring_conflicts(
        _versions,
        [
            {"platform": platform, "latest_version": "1.0.0", "minimum_version": "0.0.0"}
            for platform in ("ios", "android", "web")
        ],
    )
    _insert_ignoring_conflicts(
        _map,
        [
            {
                "id": 1,
                "tile_url_template": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                "attribution_text": "© OpenStreetMap contributors",
                "attribution_url": "https://www.openstreetmap.org/copyright",
                "min_zoom": 0,
                "max_zoom": 19,
                "default_center_lat": Decimal("43.236392"),
                "default_center_lng": Decimal("76.945728"),
            }
        ],
    )
    _insert_ignoring_conflicts(
        _parameters,
        [
            {
                "key": "events.pilot_pre_review_enabled",
                "value_type": "bool",
                "bool_value": True,
                "description": "New meetups wait for moderator review during the pilot.",
            }
        ],
    )
    _insert_ignoring_conflicts(_maintenance, [{"id": 1}])
    days = json.loads(_CALENDAR_FILE.read_text(encoding="utf-8"))["days"]
    _insert_ignoring_conflicts(
        _calendar,
        [
            {
                "day": date.fromisoformat(entry["day"]),
                "is_working_day": entry["is_working_day"],
                "note": entry["note"],
            }
            for entry in days
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in (_calendar, _maintenance, _parameters, _map, _versions):
        bind.execute(sa.delete(table))
