import copy
import os
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from tool.seed.validate_catalog_seed import (
    EXPECTED_DISTRICTS,
    MAX_DISTRICT_GAP_M2,
    NAME_LANGUAGES,
    SEED_DIR,
    SPOKEN_LANGUAGES,
    SeedDataset,
    load_dataset,
    locate,
    main,
    validate,
)

OPENAPI = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"


@pytest.fixture(scope="module")
def committed() -> SeedDataset:
    return load_dataset(SEED_DIR)


@pytest.fixture
def dataset(committed: SeedDataset) -> SeedDataset:
    return copy.deepcopy(committed)


def _district(dataset: SeedDataset, slug: str) -> dict[str, Any]:
    feature: dict[str, Any] = next(
        f for f in dataset.districts["features"] if f["properties"]["slug"] == slug
    )
    return feature


def _errors(dataset: SeedDataset) -> str:
    return "\n".join(validate(dataset).errors)


def _rect(lon0: float, lat0: float, lon1: float, lat1: float) -> list[list[float]]:
    return [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]


def _square(lon: float, lat: float, size: float) -> list[list[list[list[float]]]]:
    return [[_rect(lon, lat, lon + size, lat + size)]]


def _grid(dataset: SeedDataset, narrow_by: float = 0.0) -> None:
    """Replace every district by one cell of a 4 x 2 grid; the second cell is ``narrow_by``
    degrees narrower, leaving a strip between it and the third."""
    width, height = 0.09, 0.18
    for index, feature in enumerate(dataset.districts["features"]):
        lon0 = 76.76 + (index % 4) * width
        lat0 = 43.04 + (index // 4) * height
        lon1 = lon0 + width - (narrow_by if index == 1 else 0.0)
        feature["geometry"]["coordinates"] = [[_rect(lon0, lat0, lon1, lat0 + height)]]
        feature["properties"]["center"] = [lon0 + width / 3, lat0 + height / 2]


def test_committed_dataset_passes_with_counts(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(SEED_DIR)]) == 0

    output = capsys.readouterr().out
    assert "1 city, 8 districts, 4 languages, 0 categories" in output
    assert "categories are pending" in output


def test_committed_dataset_stays_reviewable() -> None:
    total = sum(path.stat().st_size for path in SEED_DIR.iterdir() if path.is_file())
    assert total < 1_000_000


@pytest.mark.parametrize(
    ("lon", "lat", "district"),
    [(76.976, 43.233, "medeu"), (76.949, 43.340, "turksib")],
    ids=["kok-tobe", "almaty-1-station"],
)
def test_known_points_fall_in_exactly_one_district(
    committed: SeedDataset, lon: float, lat: float, district: str
) -> None:
    assert locate(committed.districts, lon, lat) == [district]


def test_sources_name_osm_retrieval_date_and_odbl_attribution() -> None:
    sources = (SEED_DIR / "SOURCES.md").read_text(encoding="utf-8")

    assert "OpenStreetMap" in sources
    assert "© OpenStreetMap contributors" in sources
    assert "ODbL" in sources
    assert re.search(r"Retrieval date: \d{4}-\d{2}-\d{2}", sources)


def test_language_enums_match_the_contract() -> None:
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    schemas = yaml.load(OPENAPI.read_text(encoding="utf-8"), Loader=loader)["components"]["schemas"]

    assert tuple(schemas["SpokenLanguage"]["enum"]) == SPOKEN_LANGUAGES
    assert tuple(schemas["Language"]["enum"]) == NAME_LANGUAGES


@pytest.mark.parametrize("change", ["remove", "add"])
def test_wrong_district_count_names_the_expected_set(dataset: SeedDataset, change: str) -> None:
    features = dataset.districts["features"]
    if change == "remove":
        features.pop()
    else:
        extra = copy.deepcopy(features[0])
        extra["properties"]["slug"] = "kok-zhailau"
        features.append(extra)

    errors = _errors(dataset)

    assert "expected exactly 8 districts" in errors
    assert ", ".join(sorted(EXPECTED_DISTRICTS)) in errors


def test_missing_translation_names_item_and_language(dataset: SeedDataset) -> None:
    del _district(dataset, "almaly")["properties"]["names"]["kk"]
    dataset.languages[0]["names"]["kk"] = " "

    errors = _errors(dataset)

    assert "district 'almaly': name missing for language 'kk'" in errors
    assert "language 'kk': name missing for language 'kk'" in errors


@pytest.mark.parametrize("bad_slug", ["Medeu", "medeu district", "medeu-", "turksib"])
def test_bad_slug_is_named(dataset: SeedDataset, bad_slug: str) -> None:
    _district(dataset, "medeu")["properties"]["slug"] = bad_slug

    errors = _errors(dataset)

    assert repr(bad_slug) in errors
    if bad_slug == "turksib":
        assert "slug 'turksib' is duplicated" in errors
    else:
        assert f"slug {bad_slug!r} does not match" in errors


def test_unclosed_ring_is_rejected(dataset: SeedDataset) -> None:
    ring = _district(dataset, "auezov")["geometry"]["coordinates"][0][0]
    ring.pop()

    assert "district 'auezov': a ring is not closed" in _errors(dataset)


def test_wrong_geometry_type_is_rejected(dataset: SeedDataset) -> None:
    geometry = _district(dataset, "zhetysu")["geometry"]
    geometry["type"] = "Polygon"
    geometry["coordinates"] = geometry["coordinates"][0]

    assert "district 'zhetysu': geometry type must be MultiPolygon" in _errors(dataset)


def test_swapped_lat_lon_falls_outside_the_city_bbox(dataset: SeedDataset) -> None:
    geometry = _district(dataset, "alatau")["geometry"]
    geometry["coordinates"] = [
        [[[lat, lon] for lon, lat in ring] for ring in polygon]
        for polygon in geometry["coordinates"]
    ]

    errors = _errors(dataset)

    assert "district 'alatau'" in errors
    assert "outside the city bbox" in errors


def test_center_outside_boundary_is_rejected(dataset: SeedDataset) -> None:
    _district(dataset, "almaly")["properties"]["center"] = [76.976, 43.233]  # Kok-Tobe, Medeu

    assert "district 'almaly': center [76.976, 43.233] is not within its boundary" in _errors(
        dataset
    )


def test_overlap_names_both_districts(dataset: SeedDataset) -> None:
    _district(dataset, "almaly")["geometry"]["coordinates"] = _square(76.90, 43.24, 0.02)
    _district(dataset, "almaly")["properties"]["center"] = [76.91, 43.25]
    _district(dataset, "auezov")["geometry"]["coordinates"] = _square(76.91, 43.25, 0.02)
    _district(dataset, "auezov")["properties"]["center"] = [76.925, 43.265]

    errors = _errors(dataset)

    assert "districts 'almaly' and 'auezov' overlap" in errors


def test_touching_districts_do_not_overlap(dataset: SeedDataset) -> None:
    _district(dataset, "almaly")["geometry"]["coordinates"] = _square(76.90, 43.24, 0.02)
    _district(dataset, "almaly")["properties"]["center"] = [76.91, 43.25]
    _district(dataset, "auezov")["geometry"]["coordinates"] = _square(76.92, 43.24, 0.02)
    _district(dataset, "auezov")["properties"]["center"] = [76.93, 43.25]

    assert "'almaly' and 'auezov' overlap" not in _errors(dataset)


def test_category_entries_are_validated_by_the_same_rules(dataset: SeedDataset) -> None:
    dataset.categories = [
        {"slug": "board-games", "position": 0, "names": {"ru": "А", "kk": "Ә", "en": "B"}},
        {"slug": "Board Games", "position": 1, "names": {"ru": "А", "kk": "Ә", "en": "B"}},
        {"slug": "hiking", "position": 2, "names": {"ru": "А", "en": "B"}},
    ]

    result = validate(dataset)
    errors = "\n".join(result.errors)

    assert "category slug 'Board Games' does not match" in errors
    assert "category 'hiking': name missing for language 'kk'" in errors
    assert "board-games" not in errors
    assert result.counts["categories"] == 3
    assert not result.notices


def test_valid_categories_pass(dataset: SeedDataset) -> None:
    dataset.categories = [
        {"slug": "board-games", "position": 0, "names": {"ru": "А", "kk": "Ә", "en": "B"}}
    ]

    assert validate(dataset).errors == []


def test_unknown_language_code_is_rejected(dataset: SeedDataset) -> None:
    dataset.languages[3]["code"] = "de"

    errors = _errors(dataset)

    assert "language 'de': unknown code" in errors
    assert "missing codes other" in errors


def test_forbidden_word_in_a_name_is_rejected(dataset: SeedDataset) -> None:
    dataset.city["names"]["ru"] = "Алматы (проверено)"

    assert "city 'almaty': 'ru' name contains a forbidden word" in _errors(dataset)


def test_missing_file_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path)]) == 1
    assert "missing files" in capsys.readouterr().err


def test_district_grid_without_gaps_passes(dataset: SeedDataset) -> None:
    _grid(dataset)

    assert validate(dataset).errors == []


def test_strip_between_districts_names_both(dataset: SeedDataset) -> None:
    _grid(dataset, narrow_by=0.001)
    slugs = [f["properties"]["slug"] for f in dataset.districts["features"]]

    errors = _errors(dataset)

    assert f"regression limit {MAX_DISTRICT_GAP_M2:.0f} m²" in errors
    assert f"between {min(slugs[1], slugs[2])!r} and {max(slugs[1], slugs[2])!r}" in errors


def test_exterior_ring_must_be_counter_clockwise(dataset: SeedDataset) -> None:
    ring = _district(dataset, "alatau")["geometry"]["coordinates"][0][0]
    ring.reverse()

    assert "district 'alatau': an exterior ring is not counter-clockwise" in _errors(dataset)


def test_hole_must_be_clockwise_and_inside_its_exterior(dataset: SeedDataset) -> None:
    _grid(dataset)
    first = dataset.districts["features"][0]
    slug = first["properties"]["slug"]
    polygon = first["geometry"]["coordinates"][0]
    polygon.append(_rect(76.80, 43.10, 76.804, 43.104))  # counter-clockwise

    assert f"district {slug!r}: a hole is not clockwise" in _errors(dataset)

    polygon[1] = _rect(76.90, 43.10, 76.904, 43.104)[::-1]  # clockwise, in the next cell

    assert f"district {slug!r}: a hole is not inside its exterior ring" in _errors(dataset)

    polygon[1] = _rect(76.80, 43.10, 76.804, 43.104)[::-1]

    assert validate(dataset).errors == []


def test_self_intersecting_ring_is_rejected(dataset: SeedDataset) -> None:
    _grid(dataset)
    first = dataset.districts["features"][0]
    first["geometry"]["coordinates"] = [
        [[[76.76, 43.04], [76.85, 43.04], [76.76, 43.22], [76.85, 43.22], [76.76, 43.04]]]
    ]

    assert f"district {first['properties']['slug']!r}: a ring intersects itself" in _errors(dataset)


def test_repeated_consecutive_position_is_rejected(dataset: SeedDataset) -> None:
    ring = _district(dataset, "turksib")["geometry"]["coordinates"][0][0]
    ring.insert(1, list(ring[1]))

    assert "district 'turksib': a ring repeats position" in _errors(dataset)


def test_position_is_required_and_unique(dataset: SeedDataset) -> None:
    del _district(dataset, "almaly")["properties"]["position"]
    _district(dataset, "medeu")["properties"]["position"] = 0
    dataset.languages[2]["position"] = 1

    errors = _errors(dataset)

    assert "district 'almaly': position is required" in errors
    assert "district 'medeu': position 0 is already used by district 'alatau'" in errors
    assert "language 'en': position 1 is already used by language 'ru'" in errors


def test_language_order_follows_decision_d12(dataset: SeedDataset) -> None:
    dataset.languages[0]["position"], dataset.languages[1]["position"] = 1, 0

    assert "order by position must be kk, ru, en, other (Decision D-12)" in _errors(dataset)


def test_osm_relation_id_must_be_a_positive_integer(dataset: SeedDataset) -> None:
    dataset.city["osm_relation_id"] = "2465058"
    del _district(dataset, "medeu")["properties"]["osm_relation_id"]

    errors = _errors(dataset)

    assert "city 'almaty': osm_relation_id must be a positive integer" in errors
    assert "district 'medeu': osm_relation_id must be a positive integer" in errors


def test_city_must_be_one_default_object(dataset: SeedDataset) -> None:
    dataset.city["is_default"] = False

    assert "city 'almaty': is_default must be true" in _errors(dataset)

    dataset.city = [dataset.city, dataset.city]

    assert "city.json must hold exactly one city object" in _errors(dataset)


def test_duplicate_slug_does_not_replace_a_shape(dataset: SeedDataset) -> None:
    auezov = _district(dataset, "auezov")
    auezov["properties"]["slug"] = "almaly"
    auezov["geometry"] = copy.deepcopy(_district(dataset, "medeu")["geometry"])

    errors = _errors(dataset)

    assert "district slug 'almaly' is duplicated" in errors
    assert "overlap" not in errors


def test_null_properties_are_reported(dataset: SeedDataset) -> None:
    dataset.districts["features"][0]["properties"] = None

    errors = _errors(dataset)

    assert "district #0: feature has no properties" in errors
    assert "expected exactly 8 districts" in errors


def test_duplicate_language_code_is_rejected(dataset: SeedDataset) -> None:
    dataset.languages[1]["code"] = "kk"

    errors = _errors(dataset)

    assert "language 'kk': code is duplicated" in errors
    assert "missing codes ru" in errors


def test_name_and_slug_lengths_follow_the_columns(dataset: SeedDataset) -> None:
    dataset.city["names"]["en"] = "A" * 81
    dataset.categories = [
        {"slug": "a" * 65, "position": 0, "names": {"ru": "А", "kk": "Ә", "en": "B"}}
    ]

    errors = _errors(dataset)

    assert "city 'almaty': 'en' name is longer than 80 characters" in errors
    assert f"category slug {'a' * 65!r} is longer than 64 characters" in errors


def test_unexpected_name_language_is_rejected(dataset: SeedDataset) -> None:
    _district(dataset, "medeu")["properties"]["names"]["de"] = "Medeu"

    assert "district 'medeu': unexpected name language 'de'" in _errors(dataset)


def _copy_seed(tmp_path: Path) -> Path:
    target = tmp_path / "catalogs"
    shutil.copytree(SEED_DIR, target)
    return target


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"{not json", "city.json: invalid JSON"),
        (b"\xff\xfe{}", "city.json: is not valid UTF-8"),
    ],
)
def test_unreadable_content_fails_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: bytes, message: str
) -> None:
    target = _copy_seed(tmp_path)
    (target / "city.json").write_bytes(content)

    assert main([str(target)]) == 1
    assert message in capsys.readouterr().err


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs file permissions")
def test_unreadable_file_fails_cleanly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = _copy_seed(tmp_path)
    (target / "languages.json").chmod(0)
    try:
        assert main([str(target)]) == 1
    finally:
        (target / "languages.json").chmod(0o644)
    assert "languages.json: cannot be read" in capsys.readouterr().err
