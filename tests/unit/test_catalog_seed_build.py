import json
from pathlib import Path
from typing import Any

import pytest

from tool.seed.build_catalog_seed import (
    CITY,
    DISTRICTS,
    SIMPLIFY_TOLERANCE_DEG,
    BuildError,
    build,
    main,
    parse_raw,
    simplify_shared,
)
from tool.seed.geometry import (
    MultiPolygon,
    Position,
    Scanline,
    contains,
    douglas_peucker,
    interior_point,
    ring_signed_area,
    uncovered_area_m2,
)

LON0, LAT0, CELL = 76.80, 43.10, 0.05


def _rect(lon0: float, lat0: float, lon1: float, lat1: float) -> list[Position]:
    return [(lon0, lat0), (lon1, lat0), (lon1, lat1), (lon0, lat1), (lon0, lat0)]


def _element(
    relation_id: int, admin_level: str, geojson: dict[str, Any], label: Position
) -> dict[str, Any]:
    return {
        "osm_type": "relation",
        "osm_id": relation_id,
        "category": "boundary",
        "type": "administrative",
        "extratags": {"admin_level": admin_level},
        "lon": str(label[0]),
        "lat": str(label[1]),
        "geojson": geojson,
    }


def _fake_lookup() -> list[dict[str, Any]]:
    """Eight districts tiling a 4 x 2 grid, given clockwise; the first has a counter-clockwise
    hole and the second a label outside its boundary."""
    elements = [
        _element(
            CITY["osm_relation_id"],
            "4",
            {
                "type": "Polygon",
                "coordinates": [_rect(LON0, LAT0, LON0 + 4 * CELL, LAT0 + 2 * CELL)],
            },
            (LON0 + 2 * CELL, LAT0 + CELL),
        )
    ]
    for index, district in enumerate(DISTRICTS):
        lon0 = LON0 + (index % 4) * CELL
        lat0 = LAT0 + (index // 4) * CELL
        rings = [_rect(lon0, lat0, lon0 + CELL, lat0 + CELL)[::-1]]
        if index == 0:
            rings.append(_rect(lon0 + 0.01, lat0 + 0.01, lon0 + 0.012, lat0 + 0.012))
        label = (lon0 + 0.03, lat0 + 0.03) if index != 1 else (LON0 - 1.0, LAT0 - 1.0)
        elements.append(
            _element(
                district["osm_relation_id"], "6", {"type": "Polygon", "coordinates": rings}, label
            )
        )
    return elements


def _shape(coordinates: list[Any]) -> MultiPolygon:
    return [
        [[(float(x), float(y)) for x, y in ring] for ring in polygon] for polygon in coordinates
    ]


def test_douglas_peucker_keeps_endpoints_and_far_points() -> None:
    line = [(0.0, 0.0), (1.0, 0.00001), (2.0, 0.0), (3.0, 1.0), (4.0, 0.0)]

    simplified = douglas_peucker(line, 0.001)

    assert simplified[0] == line[0] and simplified[-1] == line[-1]
    assert (3.0, 1.0) in simplified
    assert (1.0, 0.00001) not in simplified
    assert douglas_peucker(line[:2], 0.001) == line[:2]


def test_uncovered_area_counts_the_part_no_shape_covers() -> None:
    outer: MultiPolygon = [[_rect(76.9, 43.2, 76.92, 43.22)]]
    left: MultiPolygon = [[_rect(76.9, 43.2, 76.91, 43.22)]]
    step, lat = 0.0002, 43.21
    rows = 100
    full = uncovered_area_m2(Scanline(outer, 43.2, step, rows), [], step, lat)

    half = uncovered_area_m2(
        Scanline(outer, 43.2, step, rows), [Scanline(left, 43.2, step, rows)], step, lat
    )

    assert full == pytest.approx(0.02 * 0.02 * 81_100 * 110_574, rel=0.01)
    assert half == pytest.approx(full / 2, rel=0.01)


def test_interior_point_of_a_zero_extent_shape_raises() -> None:
    with pytest.raises(ValueError, match="zero extent"):
        interior_point([[[(76.9, 43.2), (76.9, 43.3), (76.9, 43.2), (76.9, 43.2)]]])


def test_shared_border_stays_vertex_identical_after_simplification() -> None:
    wiggle = [
        (76.9 + (0.00001 if i % 2 else 0.0) + (0.01 if i == 25 else 0.0), 43.2 + i * 0.001)
        for i in range(51)
    ]
    wiggle = [(76.9, 43.2), *wiggle[1:-1], (76.9, 43.25)]
    left: MultiPolygon = [[[(76.85, 43.2), *wiggle, (76.85, 43.25), (76.85, 43.2)]]]
    right: MultiPolygon = [
        [[(76.95, 43.2), (76.95, 43.25), *wiggle[::-1], (76.9, 43.2), (76.95, 43.2)]]
    ]
    # Consecutive duplicates in the source must not break node detection.
    right[0][0].insert(2, right[0][0][1])

    simplified_left, simplified_right = simplify_shared([left, right], SIMPLIFY_TOLERANCE_DEG)

    def border(shape: MultiPolygon) -> set[Position]:
        return {p for p in shape[0][0] if 76.86 < p[0] < 76.94}

    assert border(simplified_left) == border(simplified_right)
    assert (76.91001, 43.225) in border(simplified_left)
    assert len(border(simplified_left)) < len(wiggle)


def test_build_writes_an_oriented_validated_dataset(tmp_path: Path) -> None:
    out = tmp_path / "catalogs"

    raw, simplified = build(_fake_lookup(), out, "2026-11-25", "2026-11-24T21:00:00+00:00")

    city = json.loads((out / "city.json").read_text(encoding="utf-8"))
    districts = json.loads((out / "districts.geojson").read_text(encoding="utf-8"))
    sources = (out / "SOURCES.md").read_text(encoding="utf-8")
    min_lon, min_lat, max_lon, max_lat = city["bbox"]
    assert [min_lon, min_lat] == [LON0, LAT0]
    assert [max_lon, max_lat] == pytest.approx([LON0 + 4 * CELL, LAT0 + 2 * CELL])
    for feature in districts["features"]:
        shape = _shape(feature["geometry"]["coordinates"])
        for polygon in shape:
            assert ring_signed_area(polygon[0]) > 0
            assert all(ring_signed_area(hole) < 0 for hole in polygon[1:])
            assert all(
                min_lon <= x <= max_lon and min_lat <= y <= max_lat
                for ring in polygon
                for x, y in ring
            )
        assert contains(shape, tuple(feature["properties"]["center"]))
    assert len(districts["features"][0]["geometry"]["coordinates"][0]) == 2
    assert json.loads((out / "categories.json").read_text(encoding="utf-8")) == []
    assert "OSM data timestamp: 2026-11-24T21:00:00+00:00" in sources
    assert "Retrieval date: 2026-11-25" in sources
    assert raw.max_overlap_m2 == simplified.max_overlap_m2 == 0
    assert not list(tmp_path.glob(".catalogs-build-*"))


def _install_sentinel(out: Path) -> None:
    out.mkdir()
    (out / "city.json").write_text("sentinel", encoding="utf-8")


def test_wrong_admin_level_fails_without_touching_files(tmp_path: Path) -> None:
    out = tmp_path / "catalogs"
    _install_sentinel(out)
    lookup = _fake_lookup()
    lookup[3]["extratags"]["admin_level"] = "8"

    with pytest.raises(BuildError, match="admin_level=6"):
        build(lookup, out, "2026-11-25")

    assert (out / "city.json").read_text(encoding="utf-8") == "sentinel"


def test_dataset_failing_validation_keeps_committed_files(tmp_path: Path) -> None:
    out = tmp_path / "catalogs"
    _install_sentinel(out)
    lookup = _fake_lookup()
    lookup[2]["geojson"] = lookup[1]["geojson"]  # two identical districts overlap
    lookup[2]["lon"], lookup[2]["lat"] = lookup[1]["lon"], lookup[1]["lat"]

    with pytest.raises(BuildError, match="fails validation"):
        build(lookup, out, "2026-11-25")

    assert (out / "city.json").read_text(encoding="utf-8") == "sentinel"
    assert not list(tmp_path.glob(".catalogs-build-*"))


@pytest.mark.parametrize("raw", [{"lookup": {"error": "x"}}, "oops", [1, 2]])
def test_malformed_nominatim_response_is_a_build_error(raw: Any) -> None:
    with pytest.raises(BuildError, match="not a list of objects"):
        parse_raw(raw)


def test_saved_response_without_status_has_no_timestamp() -> None:
    assert parse_raw([]) == ([], None)
    assert parse_raw({"lookup": [], "status": {"data_updated": "t"}}) == ([], "t")


def test_raw_replay_requires_the_retrieval_date(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--raw", str(tmp_path / "raw.json"), "--out", str(tmp_path)])

    assert exit_info.value.code == 2
