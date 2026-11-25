"""Validate the catalog seed dataset in seed/catalogs/ against the catalogs data model.

Usage (from backend/): python -m tool.seed.validate_catalog_seed [seed directory]

Offline and database-free: standard library only. Exits 1 and lists every problem found,
otherwise prints the item counts.
"""

import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tool.seed.geometry import (
    MultiPolygon,
    Ring,
    bounds,
    contains,
    gap_areas_m2,
    overlap_area_m2,
    ring_self_intersects,
    ring_signed_area,
    scan_grid,
)

SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "catalogs"

# openapi.yaml SpokenLanguage enum; a unit test keeps this in sync with docs/api/openapi.yaml.
SPOKEN_LANGUAGES = ("ru", "kk", "en", "other")
# Language list order by position (data-model/catalogs.md "Languages", Decision D-12).
LANGUAGE_ORDER = ("kk", "ru", "en", "other")
# openapi.yaml Language enum: the languages every catalog name is written in.
NAME_LANGUAGES = ("ru", "kk", "en")
EXPECTED_DISTRICTS = frozenset(
    {"alatau", "almaly", "auezov", "bostandyk", "zhetysu", "medeu", "nauryzbay", "turksib"}
)
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SLUG_MAX_LENGTH = 64  # varchar(64)
NAME_MAX_LENGTH = 80  # varchar(80)
FORBIDDEN_WORDS = ("проверено", "безопасно", "checked")
# Two districts may share at most this much area (simplification slivers), in square meters.
SLIVER_MAX_OVERLAP_M2 = 10_000.0
MAX_DISTRICT_GAP_M2 = 800_000.0
GAP_STRIP_MAX_WIDTH_DEG = 0.002
SCAN_STEP_DEG = 0.0002

FILES = ("city.json", "districts.geojson", "languages.json", "categories.json", "SOURCES.md")


class SeedLoadError(ValueError):
    pass


@dataclass
class SeedDataset:
    city: Any
    districts: Any
    languages: Any
    categories: Any


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


def load_dataset(directory: Path = SEED_DIR) -> SeedDataset:
    def read(name: str) -> Any:
        path = directory / name
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise SeedLoadError(f"{name}: cannot be read ({error.strerror or error})") from error
        except UnicodeDecodeError as error:
            raise SeedLoadError(f"{name}: is not valid UTF-8") from error
        except json.JSONDecodeError as error:
            raise SeedLoadError(f"{name}: invalid JSON ({error})") from error

    return SeedDataset(
        city=read("city.json"),
        districts=read("districts.geojson"),
        languages=read("languages.json"),
        categories=read("categories.json"),
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_slug(errors: list[str], kind: str, slug: Any, seen: set[str]) -> bool:
    """Record slug problems; return True when the slug is valid and new."""
    if not isinstance(slug, str) or not SLUG_PATTERN.fullmatch(slug):
        errors.append(f"{kind} slug {slug!r} does not match {SLUG_PATTERN.pattern}")
    elif len(slug) > SLUG_MAX_LENGTH:
        errors.append(f"{kind} slug {slug!r} is longer than {SLUG_MAX_LENGTH} characters")
    elif slug in seen:
        errors.append(f"{kind} slug {slug!r} is duplicated")
    else:
        seen.add(slug)
        return True
    return False


def _check_names(errors: list[str], label: str, names: Any) -> None:
    if not isinstance(names, Mapping):
        errors.append(f"{label}: names must be an object with {', '.join(NAME_LANGUAGES)}")
        return
    for language in NAME_LANGUAGES:
        value = names.get(language)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{label}: name missing for language {language!r}")
        elif len(value) > NAME_MAX_LENGTH:
            errors.append(f"{label}: {language!r} name is longer than {NAME_MAX_LENGTH} characters")
        elif any(word in value.casefold() for word in FORBIDDEN_WORDS):
            errors.append(f"{label}: {language!r} name contains a forbidden word")
    for language in names:
        if language not in NAME_LANGUAGES:
            errors.append(f"{label}: unexpected name language {language!r}")


def _check_position(
    errors: list[str], kind: str, label: str, item: Mapping[str, Any], seen: dict[int, str]
) -> int | None:
    if "position" not in item:
        errors.append(f"{label}: position is required")
        return None
    position = item["position"]
    if not _is_int(position) or position < 0:
        errors.append(f"{label}: position must be a non-negative integer")
        return None
    if position in seen:
        errors.append(f"{label}: position {position} is already used by {kind} {seen[position]}")
        return None
    seen[position] = label.split(" ", 1)[-1]
    return int(position)


def _check_osm_relation_id(errors: list[str], label: str, item: Mapping[str, Any]) -> None:
    value = item.get("osm_relation_id")
    if not (isinstance(value, int) and not isinstance(value, bool) and value > 0):
        errors.append(f"{label}: osm_relation_id must be a positive integer")


def _point(value: Any) -> tuple[float, float] | None:
    if isinstance(value, list) and len(value) == 2 and all(_is_number(v) for v in value):
        return float(value[0]), float(value[1])
    return None


def _in_bbox(point: tuple[float, float], bbox: Sequence[float]) -> bool:
    return bbox[0] <= point[0] <= bbox[2] and bbox[1] <= point[1] <= bbox[3]


def _validate_city(errors: list[str], city: Any) -> list[float] | None:
    if not isinstance(city, Mapping):
        errors.append("city.json must hold exactly one city object")
        return None
    label = f"city {city.get('slug')!r}"
    _check_slug(errors, "city", city.get("slug"), set())
    _check_names(errors, label, city.get("names"))
    _check_osm_relation_id(errors, label, city)
    if city.get("is_default") is not True:
        errors.append(f"{label}: is_default must be true (exactly one default city)")
    bbox = city.get("bbox")
    if not (
        isinstance(bbox, list)
        and len(bbox) == 4
        and all(_is_number(v) for v in bbox)
        and -180 <= bbox[0] < bbox[2] <= 180
        and -90 <= bbox[1] < bbox[3] <= 90
    ):
        errors.append(f"{label}: bbox must be [min_lon, min_lat, max_lon, max_lat] in WGS 84")
        return None
    center = _point(city.get("center"))
    if center is None or not _in_bbox(center, bbox):
        errors.append(f"{label}: center must be [lon, lat] inside the city bbox")
    return [float(v) for v in bbox]


def _check_ring(
    label: str, ring: Ring, is_exterior: bool, bbox: Sequence[float] | None
) -> str | None:
    if len(ring) < 4:
        return f"{label}: a ring has fewer than 4 positions"
    if ring[0] != ring[-1]:
        return f"{label}: a ring is not closed"
    repeated = next((a for a, b in zip(ring, ring[1:], strict=False) if a == b), None)
    if repeated is not None:
        return f"{label}: a ring repeats position {list(repeated)} consecutively"
    if bbox is not None:
        outside = next((p for p in ring if not _in_bbox(p, bbox)), None)
        if outside is not None:
            return (
                f"{label}: position {list(outside)} lies outside the city bbox (lat/lon swapped?)"
            )
    if ring_self_intersects(ring):
        return f"{label}: a ring intersects itself"
    area = ring_signed_area(ring)
    if is_exterior and area <= 0:
        return f"{label}: an exterior ring is not counter-clockwise (RFC 7946)"
    if not is_exterior and area >= 0:
        return f"{label}: a hole is not clockwise (RFC 7946)"
    return None


def _parse_multipolygon(
    errors: list[str], label: str, geometry: Any, bbox: Sequence[float] | None
) -> MultiPolygon | None:
    if not isinstance(geometry, Mapping) or geometry.get("type") != "MultiPolygon":
        errors.append(f"{label}: geometry type must be MultiPolygon")
        return None
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or not coordinates:
        errors.append(f"{label}: MultiPolygon has no polygons")
        return None
    shape: MultiPolygon = []
    for polygon in coordinates:
        if not isinstance(polygon, list) or not polygon:
            errors.append(f"{label}: a polygon has no rings")
            return None
        rings: list[Ring] = []
        for index, raw_ring in enumerate(polygon):
            if not isinstance(raw_ring, list):
                errors.append(f"{label}: a ring is not a list of positions")
                return None
            ring = [_point(position) for position in raw_ring]
            points = [position for position in ring if position is not None]
            if len(points) != len(ring):
                errors.append(f"{label}: a position is not [lon, lat]")
                return None
            problem = _check_ring(label, points, index == 0, bbox)
            if problem:
                errors.append(problem)
                return None
            if index > 0 and not all(contains([[rings[0]]], point) for point in points[:-1]):
                errors.append(f"{label}: a hole is not inside its exterior ring")
                return None
            rings.append(points)
        shape.append(rings)
    return shape


def _validate_districts(errors: list[str], collection: Any, bbox: Sequence[float] | None) -> int:
    if not isinstance(collection, Mapping) or collection.get("type") != "FeatureCollection":
        errors.append("districts.geojson must be a GeoJSON FeatureCollection")
        return 0
    features = collection.get("features")
    if not isinstance(features, list):
        errors.append("districts.geojson: features must be a list")
        return 0

    seen: set[str] = set()
    positions: dict[int, str] = {}
    slugs: list[str] = []
    shapes: dict[str, MultiPolygon] = {}
    for index, feature in enumerate(features):
        properties = feature.get("properties") if isinstance(feature, Mapping) else None
        if not isinstance(properties, Mapping):
            errors.append(f"district #{index}: feature has no properties")
            slugs.append(f"#{index}")
            continue
        slug = properties.get("slug")
        slugs.append(str(slug))
        label = f"district {slug!r}"
        unique = _check_slug(errors, "district", slug, seen)
        _check_names(errors, label, properties.get("names"))
        _check_position(errors, "district", label, properties, positions)
        _check_osm_relation_id(errors, label, properties)
        shape = _parse_multipolygon(errors, label, feature.get("geometry"), bbox)
        center = _point(properties.get("center"))
        if center is None:
            errors.append(f"{label}: center must be [lon, lat]")
        elif shape is not None and not contains(shape, center):
            errors.append(f"{label}: center {list(center)} is not within its boundary")
        if shape is not None and unique and isinstance(slug, str):
            shapes[slug] = shape

    if len(features) != len(EXPECTED_DISTRICTS) or set(slugs) != EXPECTED_DISTRICTS:
        expected = ", ".join(sorted(EXPECTED_DISTRICTS))
        errors.append(
            f"districts: expected exactly {len(EXPECTED_DISTRICTS)} districts ({expected}), "
            f"found {len(features)}: {', '.join(sorted(slugs))}"
        )

    _check_overlaps(errors, shapes)
    _check_gaps(errors, shapes)
    return len(features)


def _check_overlaps(errors: list[str], shapes: Mapping[str, MultiPolygon]) -> None:
    if len(shapes) < 2:
        return
    slugs = sorted(shapes)
    _, lat, _, scans = scan_grid([shapes[s] for s in slugs], SCAN_STEP_DEG)
    boxes = [bounds(shapes[s]) for s in slugs]
    for i, first in enumerate(slugs):
        for j in range(i + 1, len(slugs)):
            a, b = boxes[i], boxes[j]
            if a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]:
                continue
            area = overlap_area_m2(scans[i], scans[j], SCAN_STEP_DEG, lat)
            if area > SLIVER_MAX_OVERLAP_M2:
                errors.append(
                    f"districts {first!r} and {slugs[j]!r} overlap by about {area:.0f} m² "
                    f"(sliver tolerance {SLIVER_MAX_OVERLAP_M2:.0f} m²)"
                )


def district_gap_m2(shapes: Mapping[str, MultiPolygon]) -> dict[tuple[str, str], float]:
    """Gap area between districts per pair of slugs (a slug pair with itself is a hole)."""
    slugs = sorted(shapes)
    pairs = gap_areas_m2([shapes[s] for s in slugs], SCAN_STEP_DEG, GAP_STRIP_MAX_WIDTH_DEG)
    return {(slugs[i], slugs[j]): area for (i, j), area in pairs.items()}


def _check_gaps(errors: list[str], shapes: Mapping[str, MultiPolygon]) -> None:
    if len(shapes) < 2:
        return
    gaps = district_gap_m2(shapes)
    total = sum(gaps.values())
    if total <= MAX_DISTRICT_GAP_M2:
        return
    largest = sorted(gaps.items(), key=lambda item: item[1], reverse=True)[:3]
    details = "; ".join(
        f"inside {a!r} {area:.0f} m²" if a == b else f"between {a!r} and {b!r} {area:.0f} m²"
        for (a, b), area in largest
    )
    errors.append(
        f"districts leave about {total:.0f} m² covered by no district "
        f"(regression limit {MAX_DISTRICT_GAP_M2:.0f} m²); largest: {details}"
    )


def _validate_languages(errors: list[str], languages: Any) -> int:
    if not isinstance(languages, list):
        errors.append("languages.json must be a list")
        return 0
    codes: list[Any] = []
    positions: dict[int, str] = {}
    ordered: list[tuple[int, Any]] = []
    for item in languages:
        if not isinstance(item, Mapping):
            errors.append("languages.json: every item must be an object")
            continue
        code = item.get("code")
        label = f"language {code!r}"
        if code not in SPOKEN_LANGUAGES:
            errors.append(f"{label}: unknown code, expected one of {', '.join(SPOKEN_LANGUAGES)}")
        elif code in codes:
            errors.append(f"{label}: code is duplicated")
        codes.append(code)
        _check_names(errors, label, item.get("names"))
        position = _check_position(errors, "language", label, item, positions)
        if position is not None:
            ordered.append((position, code))
    missing = [code for code in SPOKEN_LANGUAGES if code not in codes]
    if missing:
        errors.append(f"languages: missing codes {', '.join(missing)}")
    order = tuple(code for _, code in sorted(ordered))
    if not missing and order != LANGUAGE_ORDER:
        errors.append(
            f"languages: order by position must be {', '.join(LANGUAGE_ORDER)} (Decision D-12), "
            f"found {', '.join(map(str, order))}"
        )
    return len(languages)


def _validate_categories(errors: list[str], notices: list[str], categories: Any) -> int:
    if not isinstance(categories, list):
        errors.append("categories.json must be a list")
        return 0
    if not categories:
        notices.append("categories.json is empty: categories are pending from the product owner")
    seen: set[str] = set()
    positions: dict[int, str] = {}
    for item in categories:
        if not isinstance(item, Mapping):
            errors.append("categories.json: every item must be an object")
            continue
        slug = item.get("slug")
        label = f"category {slug!r}"
        _check_slug(errors, "category", slug, seen)
        _check_names(errors, label, item.get("names"))
        _check_position(errors, "category", label, item, positions)
    return len(categories)


def validate(dataset: SeedDataset) -> ValidationResult:
    result = ValidationResult()
    bbox = _validate_city(result.errors, dataset.city)
    result.counts = {
        "city": 1 if isinstance(dataset.city, Mapping) else 0,
        "districts": _validate_districts(result.errors, dataset.districts, bbox),
        "languages": _validate_languages(result.errors, dataset.languages),
        "categories": _validate_categories(result.errors, result.notices, dataset.categories),
    }
    return result


def locate(districts: Any, lon: float, lat: float) -> list[str]:
    """Slugs of every district whose boundary contains the point."""
    found = []
    for feature in districts["features"]:
        coordinates = feature["geometry"]["coordinates"]
        shape: MultiPolygon = [
            [[(float(x), float(y)) for x, y in ring] for ring in polygon] for polygon in coordinates
        ]
        if contains(shape, (lon, lat)):
            found.append(feature["properties"]["slug"])
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    directory = Path(args[0]) if args else SEED_DIR
    missing = [name for name in FILES if not (directory / name).is_file()]
    if missing:
        print(f"seed-check: missing files in {directory}: {', '.join(missing)}", file=sys.stderr)
        return 1
    try:
        dataset = load_dataset(directory)
    except SeedLoadError as error:
        print(f"seed-check error: {error}", file=sys.stderr)
        return 1
    result = validate(dataset)
    for notice in result.notices:
        print(f"seed-check notice: {notice}")
    if result.errors:
        for message in result.errors:
            print(f"seed-check error: {message}", file=sys.stderr)
        return 1
    counts = result.counts
    print(
        f"seed-check: OK — {counts['city']} city, {counts['districts']} districts, "
        f"{counts['languages']} languages, {counts['categories']} categories"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
