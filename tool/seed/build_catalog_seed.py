"""Build the catalog seed dataset in seed/catalogs/ from OpenStreetMap boundaries.

Run manually, from backend/ (needs network unless --raw is given; never run by tests):

    ./.venv/bin/python -m tool.seed.build_catalog_seed [--save-raw out.json]
    ./.venv/bin/python -m tool.seed.build_catalog_seed --raw out.json --retrieved-on YYYY-MM-DD

Steps:
1. One Nominatim ``/lookup`` request (format jsonv2, ``polygon_geojson=1``) for the Almaty
   administrative relation (admin_level 4) and its eight district relations (admin_level 6),
   plus one ``/status`` request for the OSM data timestamp. ``--save-raw`` stores both;
   ``--raw`` replays them offline (``--retrieved-on`` is then required).
2. Every element must be a boundary=administrative relation with the expected admin level.
3. District boundaries are simplified topologically: consecutive duplicate vertices are
   dropped; vertices where three or more borders meet stay fixed; every border run between
   them is simplified once with Douglas-Peucker in a canonical direction, so neighbouring
   districts keep vertex-identical borders. A run whose simplification collapses a ring stays
   unsimplified in every shape that shares it.
4. Coordinates are rounded to 6 decimals; rings are oriented per RFC 7946.
5. Centers: the relation's Nominatim point (OSM label / admin centre) when it lies inside the
   simplified boundary, otherwise an interior point; the rounded center must stay inside.
   City bbox: bounds of the city relation.
6. Names are the official RU/KK/EN names curated below (OSM name tags are incomplete).
7. The build fails if simplification leaves more city area uncovered than the tolerance allows
   (tolerance x city perimeter) compared with the raw OSM boundaries.
8. Files are written to a temporary directory, validated, and only then replace city.json,
   districts.geojson, languages.json and SOURCES.md (an existing categories.json is kept).
"""

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tool.seed.geometry import (
    MultiPolygon,
    Position,
    Ring,
    bounds,
    contains,
    douglas_peucker,
    gap_areas_m2,
    interior_point,
    meters_per_degree,
    overlap_area_m2,
    perimeter_m,
    ring_signed_area,
    scan_grid,
    uncovered_area_m2,
)
from tool.seed.validate_catalog_seed import (
    GAP_STRIP_MAX_WIDTH_DEG,
    SCAN_STEP_DEG,
    SEED_DIR,
    SeedLoadError,
    load_dataset,
    validate,
)
from tool.seed.validate_catalog_seed import main as validate_main

NOMINATIM_URL = "https://nominatim.openstreetmap.org"
USER_AGENT = "kezin-catalog-seed-builder/1.0 (offline seed dataset build script)"
SIMPLIFY_TOLERANCE_DEG = 0.0001  # about 8 m east-west and 11 m north-south in Almaty
COORDINATE_DECIMALS = 6
CITY_ADMIN_LEVEL = "4"
DISTRICT_ADMIN_LEVEL = "6"
GENERATED_FILES = ("city.json", "districts.geojson", "languages.json", "SOURCES.md")

CITY: dict[str, Any] = {
    "slug": "almaty",
    "osm_relation_id": 2465058,
    "names": {"ru": "Алматы", "kk": "Алматы", "en": "Almaty"},
}

# Official names per language; position is the curated list order.
DISTRICTS: list[dict[str, Any]] = [
    {
        "slug": "alatau",
        "osm_relation_id": 3072216,
        "names": {"ru": "Алатауский район", "kk": "Алатау ауданы", "en": "Alatau District"},
    },
    {
        "slug": "almaly",
        "osm_relation_id": 3072807,
        "names": {"ru": "Алмалинский район", "kk": "Алмалы ауданы", "en": "Almaly District"},
    },
    {
        "slug": "auezov",
        "osm_relation_id": 3072808,
        "names": {"ru": "Ауэзовский район", "kk": "Әуезов ауданы", "en": "Auezov District"},
    },
    {
        "slug": "bostandyk",
        "osm_relation_id": 3390291,
        "names": {
            "ru": "Бостандыкский район",
            "kk": "Бостандық ауданы",
            "en": "Bostandyk District",
        },
    },
    {
        "slug": "zhetysu",
        "osm_relation_id": 3072130,
        "names": {"ru": "Жетысуский район", "kk": "Жетісу ауданы", "en": "Zhetysu District"},
    },
    {
        "slug": "medeu",
        "osm_relation_id": 3072217,
        "names": {"ru": "Медеуский район", "kk": "Медеу ауданы", "en": "Medeu District"},
    },
    {
        "slug": "nauryzbay",
        "osm_relation_id": 5460063,
        "names": {
            "ru": "Наурызбайский район",
            "kk": "Наурызбай ауданы",
            "en": "Nauryzbay District",
        },
    },
    {
        "slug": "turksib",
        "osm_relation_id": 3072001,
        "names": {"ru": "Турксибский район", "kk": "Түрксіб ауданы", "en": "Turksib District"},
    },
]

# SpokenLanguage enum; position order kk, ru, en, other (data-model/catalogs.md "Languages").
LANGUAGES: list[dict[str, Any]] = [
    {
        "code": "kk",
        "position": 0,
        "names": {"ru": "Казахский", "kk": "Қазақ тілі", "en": "Kazakh"},
    },
    {
        "code": "ru",
        "position": 1,
        "names": {"ru": "Русский", "kk": "Орыс тілі", "en": "Russian"},
    },
    {
        "code": "en",
        "position": 2,
        "names": {"ru": "Английский", "kk": "Ағылшын тілі", "en": "English"},
    },
    {
        "code": "other",
        "position": 3,
        "names": {"ru": "Другой", "kk": "Басқа", "en": "Other"},
    },
]


class BuildError(RuntimeError):
    pass


@dataclass(frozen=True)
class Metrics:
    vertices: int
    max_overlap_m2: float
    city_uncovered_m2: float
    district_gap_m2: float


def _get_json(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise BuildError(f"Nominatim answered HTTP {error.code} for {url}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise BuildError(f"Nominatim is unreachable ({error})") from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise BuildError(f"Nominatim returned a non-JSON response for {url}") from error


def fetch_nominatim(relation_ids: list[int]) -> dict[str, Any]:
    """Fetch the boundary relations and, when available, the OSM data timestamp."""
    query = urllib.parse.urlencode(
        {
            "osm_ids": ",".join(f"R{relation_id}" for relation_id in relation_ids),
            "format": "jsonv2",
            "polygon_geojson": 1,
            "namedetails": 1,
            "extratags": 1,
        }
    )
    lookup = _get_json(f"{NOMINATIM_URL}/lookup?{query}")
    try:
        status = _get_json(f"{NOMINATIM_URL}/status?format=json")
    except BuildError:
        status = None
    return {"lookup": lookup, "status": status}


def parse_raw(raw: Any) -> tuple[list[dict[str, Any]], str | None]:
    """Split a saved or fetched response into lookup elements and the OSM data timestamp."""
    status: Any = None
    if isinstance(raw, dict):
        lookup, status = raw.get("lookup"), raw.get("status")
    else:
        lookup = raw
    if not isinstance(lookup, list) or not all(isinstance(e, dict) for e in lookup):
        raise BuildError("the Nominatim lookup response is not a list of objects")
    updated = status.get("data_updated") if isinstance(status, dict) else None
    return lookup, updated if isinstance(updated, str) else None


def _element(
    by_id: dict[int, dict[str, Any]], relation_id: int, admin_level: str
) -> dict[str, Any]:
    element = by_id.get(relation_id)
    if element is None:
        raise BuildError(f"the Nominatim response lacks relation {relation_id}")
    level = (element.get("extratags") or {}).get("admin_level")
    if (
        element.get("osm_type") != "relation"
        or element.get("category") != "boundary"
        or element.get("type") != "administrative"
        or level != admin_level
    ):
        raise BuildError(
            f"relation {relation_id} is not a boundary=administrative relation with "
            f"admin_level={admin_level} (got {element.get('osm_type')}, "
            f"{element.get('category')}={element.get('type')}, admin_level={level})"
        )
    geometry = element.get("geojson")
    if not isinstance(geometry, dict) or geometry.get("type") not in ("Polygon", "MultiPolygon"):
        raise BuildError(f"relation {relation_id} has no polygon geometry")
    try:
        float(element["lon"]), float(element["lat"])
    except (KeyError, TypeError, ValueError) as error:
        raise BuildError(f"relation {relation_id} has no label point") from error
    return element


def _to_multipolygon(geometry: dict[str, Any]) -> MultiPolygon:
    if geometry["type"] == "Polygon":
        parts = [geometry["coordinates"]]
    elif geometry["type"] == "MultiPolygon":
        parts = geometry["coordinates"]
    else:
        raise BuildError(f"unexpected geometry type {geometry['type']}")
    return [[[(float(x), float(y)) for x, y in ring] for ring in polygon] for polygon in parts]


def _clean(ring: Ring) -> Ring:
    """Open ring without consecutive duplicates (the closing point is dropped)."""
    points: Ring = []
    for point in ring:
        if not points or points[-1] != point:
            points.append(point)
    while len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < 3:
        raise BuildError("a source ring has fewer than 3 distinct positions")
    return points


def _round_ring(ring: Ring) -> Ring:
    rounded: Ring = []
    for x, y in ring:
        point = (round(x, COORDINATE_DECIMALS), round(y, COORDINATE_DECIMALS))
        if not rounded or rounded[-1] != point:
            rounded.append(point)
    if rounded[0] != rounded[-1]:
        rounded.append(rounded[0])
    return rounded


type RunKey = tuple[Position, ...]


def _canonical(run: list[Position]) -> tuple[RunKey, bool]:
    """Key of a border run independent of direction, and whether ``run`` is reversed in it."""
    reverse = run[0] > run[-1] or (run[0] == run[-1] and run[1] > run[-2])
    return (tuple(run[::-1]) if reverse else tuple(run)), reverse


def simplify_shared(shapes: list[MultiPolygon], tolerance: float) -> list[MultiPolygon]:
    """Simplify shapes that share borders so that every shared border stays vertex-identical."""
    cleaned = [[[_clean(ring) for ring in polygon] for polygon in shape] for shape in shapes]
    neighbours: dict[Position, set[Position]] = {}
    for shape in cleaned:
        for polygon in shape:
            for points in polygon:
                for index, point in enumerate(points):
                    linked = neighbours.setdefault(point, set())
                    linked.add(points[index - 1])
                    linked.add(points[(index + 1) % len(points)])

    def runs_of(points: Ring) -> list[list[Position]]:
        nodes = [index for index, point in enumerate(points) if len(neighbours[point]) > 2]
        if not nodes:
            nodes = [points.index(min(points))]
        start = nodes[0]
        rotated = points[start:] + points[:start] + [points[start]]
        bounds_ = [index - start for index in nodes] + [len(points)]
        return [
            rotated[first : last + 1] for first, last in zip(bounds_, bounds_[1:], strict=False)
        ]

    ring_runs: list[list[list[list[list[Position]]]]] = [
        [[runs_of(ring) for ring in polygon] for polygon in shape] for shape in cleaned
    ]
    unsimplified: set[RunKey] = set()
    while True:
        cache: dict[RunKey, list[Position]] = {}
        collapsed: set[RunKey] = set()
        result: list[MultiPolygon] = []
        for shape_runs in ring_runs:
            new_shape: MultiPolygon = []
            for polygon_runs in shape_runs:
                new_polygon: list[Ring] = []
                for runs in polygon_runs:
                    ring: Ring = [runs[0][0]]
                    keys = []
                    for run in runs:
                        key, reverse = _canonical(run)
                        keys.append(key)
                        if key not in cache:
                            cache[key] = (
                                list(key)
                                if key in unsimplified
                                else douglas_peucker(list(key), tolerance)
                            )
                        simplified = cache[key][::-1] if reverse else cache[key]
                        ring.extend(simplified[1:])
                    rounded = _round_ring(ring)
                    if len(rounded) < 4:
                        collapsed.update(keys)
                    new_polygon.append(rounded)
                new_shape.append(new_polygon)
            result.append(new_shape)
        if not collapsed:
            return result
        if collapsed <= unsimplified:
            raise BuildError("a ring collapses after rounding even without simplification")
        unsimplified |= collapsed


def _orient(shape: MultiPolygon) -> MultiPolygon:
    """RFC 7946: exterior rings counter-clockwise, holes clockwise."""
    oriented: MultiPolygon = []
    for polygon in shape:
        rings = []
        for index, ring in enumerate(polygon):
            ccw = ring_signed_area(ring) > 0
            rings.append(ring if ccw == (index == 0) else ring[::-1])
        oriented.append(rings)
    return oriented


def _round_point(point: Position) -> Position:
    return round(point[0], COORDINATE_DECIMALS), round(point[1], COORDINATE_DECIMALS)


def _center(element: dict[str, Any], shape: MultiPolygon, slug: str) -> list[float]:
    for candidate in ((float(element["lon"]), float(element["lat"])), None):
        point = _round_point(candidate if candidate is not None else interior_point(shape))
        if contains(shape, point):
            return list(point)
    raise BuildError(f"no rounded center of {slug!r} lies inside its boundary")


def _geometry_json(shape: MultiPolygon) -> str:
    polygons = []
    for polygon in shape:
        rings = ",\n          ".join(
            json.dumps([list(point) for point in ring], separators=(",", ":")) for ring in polygon
        )
        polygons.append(f"[\n          {rings}\n        ]")
    body = ",\n        ".join(polygons)
    return f'{{"type": "MultiPolygon", "coordinates": [\n        {body}\n      ]}}'


def _districts_json(features: list[dict[str, Any]], shapes: list[MultiPolygon]) -> str:
    rendered = []
    for feature, shape in zip(features, shapes, strict=True):
        properties = json.dumps(feature, ensure_ascii=False)
        rendered.append(
            "    {\n"
            '      "type": "Feature",\n'
            f'      "properties": {properties},\n'
            f'      "geometry": {_geometry_json(shape)}\n'
            "    }"
        )
    return (
        '{\n  "type": "FeatureCollection",\n  "features": [\n' + ",\n".join(rendered) + "\n  ]\n}\n"
    )


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def measure(city: MultiPolygon, shapes: list[MultiPolygon]) -> Metrics:
    _, lat, _, scans = scan_grid([city, *shapes], SCAN_STEP_DEG)
    city_scan, district_scans = scans[0], scans[1:]
    max_overlap = max(
        overlap_area_m2(a, b, SCAN_STEP_DEG, lat)
        for i, a in enumerate(district_scans)
        for b in district_scans[i + 1 :]
    )
    return Metrics(
        vertices=sum(len(ring) for shape in shapes for polygon in shape for ring in polygon),
        max_overlap_m2=max_overlap,
        city_uncovered_m2=uncovered_area_m2(city_scan, district_scans, SCAN_STEP_DEG, lat),
        district_gap_m2=sum(gap_areas_m2(shapes, SCAN_STEP_DEG, GAP_STRIP_MAX_WIDTH_DEG).values()),
    )


def _sources_md(
    retrieved_on: str, osm_data_updated: str | None, raw: Metrics, simplified: Metrics
) -> str:
    relation_rows = "\n".join(
        f"| {item['slug']} | [{item['osm_relation_id']}]"
        f"(https://www.openstreetmap.org/relation/{item['osm_relation_id']}) |"
        for item in [CITY, *DISTRICTS]
    )
    timestamp = osm_data_updated or "not recorded (the saved Nominatim response has no status)"
    return f"""# Sources

Boundaries, centers and the city bounding box in this folder are derived from
**OpenStreetMap** data.

**© OpenStreetMap contributors.** The data is available under the Open Database License
(ODbL) 1.0: https://www.openstreetmap.org/copyright — this derived dataset is distributed under
the same licence and must keep this attribution.

- Origin: OpenStreetMap administrative boundary relations (city: `admin_level=4`;
  districts: `admin_level=6`), retrieved through the Nominatim `/lookup` API
  (`{NOMINATIM_URL}/lookup`, `format=jsonv2`, `polygon_geojson=1`).
- Retrieval date: {retrieved_on} (UTC).
- OSM data timestamp: {timestamp}.
- Processing: `backend/tool/seed/build_catalog_seed.py` — shared-border Douglas-Peucker
  simplification with tolerance {SIMPLIFY_TOLERANCE_DEG}° ({COORDINATE_DECIMALS} decimals),
  RFC 7946 ring orientation, centers from the OSM label point when inside the boundary.
- Names: official RU/KK/EN names curated in the build script, not taken from OSM tags.
- Languages and categories: not derived from OSM.

## Geometry figures

The OSM district boundaries themselves leave some city area in no district; the dataset keeps
them faithful to OSM rather than closing those gaps.

| measure | raw OSM | committed (simplified) |
|---|---|---|
| district vertices | {raw.vertices} | {simplified.vertices} |
| largest overlap of two districts | {raw.max_overlap_m2:.0f} m² | {simplified.max_overlap_m2:.0f} m² |
| city area in no district | {raw.city_uncovered_m2:.0f} m² | {simplified.city_uncovered_m2:.0f} m² |
| gap between districts (validator measure) | {raw.district_gap_m2:.0f} m² | {simplified.district_gap_m2:.0f} m² |

## Relations

| item | OSM relation |
|---|---|
{relation_rows}
"""


def build(
    lookup: list[dict[str, Any]],
    out_dir: Path,
    retrieved_on: str,
    osm_data_updated: str | None = None,
) -> tuple[Metrics, Metrics]:
    """Build, validate and install the dataset; returns (raw, simplified) metrics."""
    by_id: dict[int, dict[str, Any]] = {}
    for element in lookup:
        try:
            by_id[int(element["osm_id"])] = element
        except (KeyError, TypeError, ValueError) as error:
            raise BuildError("a Nominatim element has no numeric osm_id") from error
    city_element = _element(by_id, CITY["osm_relation_id"], CITY_ADMIN_LEVEL)
    district_elements = [
        _element(by_id, d["osm_relation_id"], DISTRICT_ADMIN_LEVEL) for d in DISTRICTS
    ]

    city_shape = _to_multipolygon(city_element["geojson"])
    raw_shapes = [_to_multipolygon(element["geojson"]) for element in district_elements]
    shapes = [_orient(shape) for shape in simplify_shared(raw_shapes, SIMPLIFY_TOLERANCE_DEG)]

    raw_metrics = measure(city_shape, raw_shapes)
    metrics = measure(city_shape, shapes)
    min_lon, min_lat, max_lon, max_lat = bounds(city_shape)
    lat = (min_lat + max_lat) / 2.0
    allowed = SIMPLIFY_TOLERANCE_DEG * max(meters_per_degree(lat)) * perimeter_m(city_shape, lat)
    added = metrics.city_uncovered_m2 - raw_metrics.city_uncovered_m2
    if added > allowed:
        raise BuildError(
            f"simplification leaves {added:.0f} m² more city area uncovered than the raw OSM "
            f"boundaries (allowed {allowed:.0f} m²)"
        )

    factor = 10**COORDINATE_DECIMALS
    city = {
        "slug": CITY["slug"],
        "names": CITY["names"],
        "center": _center(city_element, city_shape, CITY["slug"]),
        "bbox": [
            math.floor(min_lon * factor) / factor,
            math.floor(min_lat * factor) / factor,
            math.ceil(max_lon * factor) / factor,
            math.ceil(max_lat * factor) / factor,
        ],
        "is_default": True,
        "osm_relation_id": CITY["osm_relation_id"],
    }
    features = [
        {
            "slug": district["slug"],
            "names": district["names"],
            "center": _center(element, shape, district["slug"]),
            "position": position,
            "osm_relation_id": district["osm_relation_id"],
        }
        for position, (district, element, shape) in enumerate(
            zip(DISTRICTS, district_elements, shapes, strict=True)
        )
    ]

    out_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".catalogs-build-", dir=out_dir.parent))
    try:
        _write_json(staging / "city.json", city)
        (staging / "districts.geojson").write_text(
            _districts_json(features, shapes), encoding="utf-8"
        )
        _write_json(staging / "languages.json", LANGUAGES)
        existing_categories = out_dir / "categories.json"
        if existing_categories.exists():
            shutil.copyfile(existing_categories, staging / "categories.json")
        else:
            _write_json(staging / "categories.json", [])
        (staging / "SOURCES.md").write_text(
            _sources_md(retrieved_on, osm_data_updated, raw_metrics, metrics), encoding="utf-8"
        )
        try:
            result = validate(load_dataset(staging))
        except SeedLoadError as error:
            raise BuildError(f"the built dataset cannot be read: {error}") from error
        if result.errors:
            raise BuildError(
                "the built dataset fails validation; committed files are unchanged:\n  "
                + "\n  ".join(result.errors)
            )
        names = [*GENERATED_FILES]
        if not existing_categories.exists():
            names.append("categories.json")
        for name in names:
            os.replace(staging / name, out_dir / name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return raw_metrics, metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build seed/catalogs from OpenStreetMap.")
    parser.add_argument("--raw", type=Path, help="replay a saved Nominatim response")
    parser.add_argument("--save-raw", type=Path, help="save the Nominatim response here")
    parser.add_argument(
        "--retrieved-on",
        help="retrieval date for SOURCES.md (YYYY-MM-DD); required with --raw, default today (UTC)",
    )
    parser.add_argument("--out", type=Path, default=SEED_DIR)
    args = parser.parse_args(argv)
    if args.raw and not args.retrieved_on:
        parser.error("--raw needs --retrieved-on: the date the saved response was fetched")

    try:
        if args.raw:
            try:
                raw = json.loads(args.raw.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
                raise BuildError(f"cannot read {args.raw}: {error}") from error
        else:
            raw = fetch_nominatim(
                [CITY["osm_relation_id"], *(d["osm_relation_id"] for d in DISTRICTS)]
            )
        if args.save_raw:
            args.save_raw.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        lookup, osm_data_updated = parse_raw(raw)
        retrieved_on = args.retrieved_on or _today()
        raw_metrics, metrics = build(lookup, args.out, retrieved_on, osm_data_updated)
    except BuildError as error:
        print(f"build_catalog_seed: {error}", file=sys.stderr)
        return 1
    for label, m in (("raw", raw_metrics), ("simplified", metrics)):
        print(
            f"{label}: {m.vertices} vertices, largest overlap {m.max_overlap_m2:.0f} m², "
            f"city area in no district {m.city_uncovered_m2:.0f} m², "
            f"gap between districts {m.district_gap_m2:.0f} m²"
        )
    return validate_main([str(args.out)])


def _today() -> str:
    import datetime as dt

    return dt.datetime.now(dt.UTC).date().isoformat()


if __name__ == "__main__":
    sys.exit(main())
