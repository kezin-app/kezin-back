# Catalog seed data

Seed files for the catalogs module (data model: `contracts/data-model/catalogs.md`,
Decisions Q-CATALOGS-1 and Q-DISTRICT). The catalogs story's Alembic data migration loads these
files unchanged; nothing in the platform reads them at runtime. Geometry is derived from
OpenStreetMap — see `SOURCES.md` for origin, retrieval date and the ODbL attribution, which must
be kept wherever the data is redistributed.

Check them offline with `make seed-check` (from `backend/`).

## Files

All coordinates are WGS 84 (EPSG:4326) in GeoJSON order: `[lon, lat]`. Every `names` object has
exactly the keys `ru`, `kk` and `en`, each a non-empty string of at most 80 characters. Slugs
match `^[a-z0-9]+(-[a-z0-9]+)*$`, are at most 64 characters and never change once released.

| file | content |
|---|---|
| `city.json` | one object: `slug`, `names`, `center` `[lon, lat]`, `bbox` `[min_lon, min_lat, max_lon, max_lat]`, `is_default`, `osm_relation_id` |
| `districts.geojson` | `FeatureCollection` of 8 features; `properties`: `slug`, `names`, `center` `[lon, lat]` (inside the boundary), `position`, `osm_relation_id`; `geometry`: `MultiPolygon` (RFC 7946 orientation) |
| `languages.json` | list of `{code, position, names}` for every `SpokenLanguage` value (`ru`, `kk`, `en`, `other`), positions kk, ru, en, other |
| `categories.json` | list of `{slug, position, names}`; 16 starter categories drafted for development, to be confirmed by the product owner (Q-E4-1) |
| `SOURCES.md` | data origin and licence |

## Loading in the catalogs migration

- `catalog_cities`: one row from `city.json`;
  `center` → `ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography`;
  `bbox` → `ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, 4326)::geography`;
  `is_default` from the file, `position` 0, `state` `active`.
- `catalog_districts`: one row per feature, `city_id` of the Almaty row;
  `boundary` → `ST_SetSRID(ST_GeomFromGeoJSON(<geometry>), 4326)::geography`; `center` as above;
  `position` from the properties; `state` `active`. `osm_relation_id` is provenance only and has
  no column.
- Geodesic vs planar: the files are planar lon/lat coordinates and every check here
  (point-in-polygon, overlaps, gaps) is planar. Cast to `geography`, PostGIS treats each edge as
  a geodesic; with edges of at most about 5.3 km the two differ by well under a metre, so
  `resolve_district` (`ST_Covers` on `boundary`) agrees with the validator except for points
  practically on a border.
- Languages have no table (data model "Languages"): `languages.json` feeds the localized names
  of the `SpokenLanguage` values (localization catalog `language_<code>` keys) and their order.
- `catalog_categories`: one row per item; `state` `active`.
- Generate row ids in the migration (uuid4) and look rows up by `slug` in later migrations;
  never key data migrations on ids from a particular database.
- Ship `seed/` in the image (Dockerfile / `.dockerignore`) in the story that adds the migration.

## Attribution

The boundaries are ODbL data. If they are ever served (for example a district outline in an API
response or a tile/GeoJSON layer) or drawn on a map, the client or page that shows them must
display "© OpenStreetMap contributors" with a link to https://www.openstreetmap.org/copyright,
as `SOURCES.md` requires. Names and slugs are not OSM-derived.

## Checks

`make seed-check` runs the validator. It is not part of `make validate`; there the unit test
`tests/unit/test_catalog_seed.py` validates the committed dataset instead.

Besides schema, names, slugs, positions, ring validity, RFC 7946 orientation, bbox containment,
centers and overlaps, the validator measures the gap between districts: area enclosed by the
districts but covered by none, plus strips at most `GAP_STRIP_MAX_WIDTH_DEG` (0.002°) wide
between two different districts. The OSM district boundaries are kept faithful to OSM, and OSM
itself leaves about 1.2 km² of the city in no district (`SOURCES.md` records the raw and
simplified figures), so the gap cannot be zero. `MAX_DISTRICT_GAP_M2` (800,000 m²) is a
regression limit set just above the committed measure (about 780,600 m²): a rebuild or edit that
opens new gaps fails, and a deliberate change to the boundaries must re-measure and lower or
raise the limit in the same change. Points in a gap get no district, as for points outside the
city (Decision Q-DISTRICT).

## Adding categories

1. Get the slugs and RU/KK/EN names from the product owner (do not invent them).
2. Add `{"slug": "...", "position": N, "names": {"ru": "...", "kk": "...", "en": "..."}}` items to
   `categories.json` and run `make seed-check`.
3. After the first release, a change is a new data migration (Decision Q-ADMIN-CATALOGS-1):
   archive instead of delete, and never rename a slug.

## Regenerating boundaries

`./.venv/bin/python -m tool.seed.build_catalog_seed --save-raw <file>` (network: one Nominatim
`/lookup` and one `/status` request) builds the files in a temporary directory, validates them
and only then replaces `city.json`, `districts.geojson`, `languages.json` and `SOURCES.md`; an
existing `categories.json` is kept. Replay a saved response offline with
`--raw <file> --retrieved-on <YYYY-MM-DD>`. The build fails when simplification leaves more city
area uncovered than the tolerance allows. Review the diff: a changed boundary changes which
district existing events derive.
