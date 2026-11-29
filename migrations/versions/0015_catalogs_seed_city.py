"""catalogs seed city and districts

Loads Almaty and its 8 districts from `seed/catalogs/city.json` and `districts.geojson`
(loading rules in `seed/catalogs/README.md`). Ids are uuid5 of the URL namespace and
`kezin:catalogs:<kind>:<slug>` (D-E4-1), so the Almaty id equals the one the epic 3 interim
adapter already hands out. Rows are keyed by slug and inserted with `ON CONFLICT DO NOTHING` (any conflict), so a
database seeded by hand does not fail. The revision is frozen: it uses `sa.table` snippets, not
module models. The downgrade deletes the seeded rows by slug.

Revision ID: 0015_catalogs_seed_city
Revises: 0014_catalogs_schema
Create Date: 2026-11-29 10:05:00.000000
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op

revision: str = "0015_catalogs_seed_city"
down_revision: str | Sequence[str] | None = "0014_catalogs_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "catalogs"
_POINT = "CAST(ST_SetSRID(ST_MakePoint(:lng, :lat), 4326) AS geography)"


def _seed_id(kind: str, slug: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:catalogs:{kind}:{slug}")


def _read(name: str) -> Any:
    return json.loads((SEED_DIR / name).read_text(encoding="utf-8"))


_INSERT_CITY = sa.text(
    f"""
    INSERT INTO catalog_cities
        (id, slug, name_ru, name_kk, name_en, center, bbox, is_default, position, state)
    VALUES (
        :id, :slug, :name_ru, :name_kk, :name_en,
        {_POINT},
        CAST(ST_MakeEnvelope(:min_lng, :min_lat, :max_lng, :max_lat, 4326) AS geography),
        :is_default, 0, 'active'
    )
    ON CONFLICT DO NOTHING
    """
)
_INSERT_DISTRICT = sa.text(
    f"""
    INSERT INTO catalog_districts
        (id, city_id, slug, name_ru, name_kk, name_en, boundary, center, position, state)
    VALUES (
        :id, (SELECT id FROM catalog_cities WHERE slug = :city_slug),
        :slug, :name_ru, :name_kk, :name_en,
        CAST(ST_SetSRID(ST_Multi(ST_GeomFromGeoJSON(:geometry)), 4326) AS geography),
        {_POINT},
        :position, 'active'
    )
    ON CONFLICT DO NOTHING
    """
)


def upgrade() -> None:
    city = _read("city.json")
    connection = op.get_bind()
    min_lng, min_lat, max_lng, max_lat = city["bbox"]
    connection.execute(
        _INSERT_CITY,
        {
            "id": _seed_id("city", city["slug"]),
            "slug": city["slug"],
            "name_ru": city["names"]["ru"],
            "name_kk": city["names"]["kk"],
            "name_en": city["names"]["en"],
            "lng": city["center"][0],
            "lat": city["center"][1],
            "min_lng": min_lng,
            "min_lat": min_lat,
            "max_lng": max_lng,
            "max_lat": max_lat,
            "is_default": city["is_default"],
        },
    )
    for feature in _read("districts.geojson")["features"]:
        properties = feature["properties"]
        connection.execute(
            _INSERT_DISTRICT,
            {
                "id": _seed_id("district", properties["slug"]),
                "city_slug": city["slug"],
                "slug": properties["slug"],
                "name_ru": properties["names"]["ru"],
                "name_kk": properties["names"]["kk"],
                "name_en": properties["names"]["en"],
                "geometry": json.dumps(feature["geometry"]),
                "lng": properties["center"][0],
                "lat": properties["center"][1],
                "position": properties["position"],
            },
        )


def downgrade() -> None:
    city_slug = _read("city.json")["slug"]
    district_slugs = [
        feature["properties"]["slug"] for feature in _read("districts.geojson")["features"]
    ]
    connection = op.get_bind()
    connection.execute(
        sa.text(
            "DELETE FROM catalog_districts WHERE slug = ANY(:slugs) "
            "AND city_id IN (SELECT id FROM catalog_cities WHERE slug = :city_slug)"
        ),
        {"slugs": district_slugs, "city_slug": city_slug},
    )
    connection.execute(
        sa.text(
            "DELETE FROM catalog_cities WHERE slug = :city_slug "
            "AND NOT EXISTS (SELECT 1 FROM catalog_districts WHERE city_id = catalog_cities.id)"
        ),
        {"city_slug": city_slug},
    )
