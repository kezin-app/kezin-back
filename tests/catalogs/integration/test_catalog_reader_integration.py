"""`CatalogsCatalogReader` over the migrated catalog tables (story 4-2): every method of the
port, archived rows, the language fallback, district resolution and the seed id parity."""

import json
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from sqlalchemy import text

from app.modules.catalogs.public.catalog_reader import CatalogsCatalogReader
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

SEED_DIR = Path(__file__).resolve().parents[3] / "seed" / "catalogs"
ALMATY_ID = UUID("2a28dc09-fb56-53ec-ad97-5bca5d84256a")
ASTANA_POINT = (51.128, 71.430)
SQUARE = "ST_Multi(ST_MakeEnvelope({x0}, {y0}, {x1}, {y1}, 4326))"


def _seed_id(kind: str, slug: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:catalogs:{kind}:{slug}")


def _read(call: Callable[[CatalogsCatalogReader], Any]) -> Any:
    async def operation(session: Any) -> Any:
        return await call(CatalogsCatalogReader(session))

    return run_db_operation(operation)


def _execute(statement: str, **params: Any) -> list[Any]:
    async def operation(session: Any) -> list[Any]:
        result = await session.execute(text(statement), params)
        rows = list(result.all()) if result.returns_rows else []
        await session.commit()
        return rows

    return run_db_operation(operation)


def test_seed_ids_match_the_deterministic_ids_of_the_interim_adapter() -> None:
    city = json.loads((SEED_DIR / "city.json").read_text(encoding="utf-8"))
    districts = json.loads((SEED_DIR / "districts.geojson").read_text(encoding="utf-8"))
    categories = json.loads((SEED_DIR / "categories.json").read_text(encoding="utf-8"))
    assert _seed_id("city", city["slug"]) == ALMATY_ID

    stored_districts = {
        row.slug: row.id for row in _execute("SELECT id, slug FROM catalog_districts")
    }
    stored_categories = {
        row.slug: row.id for row in _execute("SELECT id, slug FROM catalog_categories")
    }

    expected_districts = {
        f["properties"]["slug"]: _seed_id("district", f["properties"]["slug"])
        for f in districts["features"]
    }
    assert len(expected_districts) == 8
    assert expected_districts.items() <= stored_districts.items()
    expected_categories = {c["slug"]: _seed_id("category", c["slug"]) for c in categories}
    assert expected_categories.items() <= stored_categories.items()


def test_the_default_city_is_almaty_with_its_bbox_and_names() -> None:
    city = json.loads((SEED_DIR / "city.json").read_text(encoding="utf-8"))

    assert _read(lambda reader: reader.get_default_city_id()) == ALMATY_ID
    bbox = _read(lambda reader: reader.get_city_bbox(ALMATY_ID))
    assert bbox == pytest.approx(tuple(city["bbox"]))
    kk, ru, en, other = (
        _read(lambda reader, lang=lang: reader.get_cities([ALMATY_ID], lang))[ALMATY_ID]
        for lang in ("kk", "ru", "en", "de")
    )
    assert (kk.name, ru.name, en.name) == (
        city["names"]["kk"],
        city["names"]["ru"],
        city["names"]["en"],
    )
    assert other.name == ru.name
    assert (en.slug, en.is_active) == ("almaty", True)


def test_unknown_ids_are_absent_and_no_ids_is_empty() -> None:
    unknown = uuid4()

    assert _read(lambda reader: reader.get_cities([unknown], "ru")) == {}
    assert _read(lambda reader: reader.get_districts([unknown], "ru")) == {}
    assert _read(lambda reader: reader.get_categories([unknown], "ru")) == {}
    assert _read(lambda reader: reader.get_cities([], "ru")) == {}
    assert _read(lambda reader: reader.get_city_bbox(unknown)) is None
    assert _read(lambda reader: reader.get_district_center(unknown)) is None


def test_districts_resolve_with_names_and_centres() -> None:
    districts = json.loads((SEED_DIR / "districts.geojson").read_text(encoding="utf-8"))
    feature = districts["features"][0]["properties"]
    district_id = _seed_id("district", feature["slug"])

    found = _read(lambda reader: reader.get_districts([district_id], "en"))[district_id]
    center = _read(lambda reader: reader.get_district_center(district_id))

    assert (found.name, found.slug, found.is_active) == (
        feature["names"]["en"],
        feature["slug"],
        True,
    )
    assert center == pytest.approx((feature["center"][1], feature["center"][0]))


def test_each_seeded_district_resolves_from_a_point_inside_it() -> None:
    rows = _execute(
        "SELECT id, ST_Y(ST_PointOnSurface(boundary::geometry)) AS lat, "
        "ST_X(ST_PointOnSurface(boundary::geometry)) AS lng FROM catalog_districts "
        "WHERE city_id = :city AND state = 'active'",
        city=ALMATY_ID,
    )
    assert len(rows) == 8

    for row in rows:
        resolved = _read(lambda reader, r=row: reader.resolve_district(ALMATY_ID, r.lat, r.lng))
        assert resolved is not None
    assert {
        _read(lambda reader, r=row: reader.resolve_district(ALMATY_ID, r.lat, r.lng))
        for row in rows
    } <= {row.id for row in rows}


def test_a_point_outside_every_district_resolves_to_none() -> None:
    lat, lng = ASTANA_POINT

    assert _read(lambda reader: reader.resolve_district(ALMATY_ID, lat, lng)) is None
    assert _read(lambda reader: reader.resolve_district(uuid4(), 43.25, 76.9)) is None


@pytest.mark.parametrize(
    ("lat", "lng"), [(91.0, 10.0), (-91.0, 10.0), (10.0, 181.0), (10.0, -181.0)]
)
def test_coordinates_out_of_range_are_refused(lat: float, lng: float) -> None:
    with pytest.raises(ValueError):
        _read(lambda reader: reader.resolve_district(ALMATY_ID, lat, lng))


@pytest.fixture()
def synthetic_rows() -> Generator[dict[str, UUID]]:
    """A far-away city with two overlapping districts, one archived category, and a second
    archived district; the tables are exempt from the per-test reset, so they are removed."""
    ids = {name: uuid4() for name in ("city", "first", "second", "archived", "category")}
    _execute(
        "INSERT INTO catalog_cities (id, slug, name_ru, name_kk, name_en, center, bbox, state) "
        "VALUES (:city, 'test-reader-city', 'Город', 'Қала', 'City', "
        "CAST(ST_SetSRID(ST_MakePoint(10.5, 10.5), 4326) AS geography), "
        "CAST(ST_MakeEnvelope(10, 10, 12, 12, 4326) AS geography), 'archived')",
        city=ids["city"],
    )
    for key, slug, position, state, box in (
        ("first", "b-first", 1, "active", (10, 10, 11, 11)),
        ("second", "a-second", 1, "active", (10.5, 10, 11.5, 11)),
        ("archived", "z-archived", 0, "archived", (10, 10, 11, 11)),
    ):
        _execute(
            "INSERT INTO catalog_districts (id, city_id, slug, name_ru, name_kk, name_en, "
            "boundary, center, position, state) VALUES (:id, :city, :slug, 'Район', 'Аудан', "
            "'District', CAST(" + SQUARE.format(x0=box[0], y0=box[1], x1=box[2], y1=box[3]) + " "
            "AS geography), CAST(ST_SetSRID(ST_MakePoint(10.5, 10.5), 4326) AS geography), "
            ":position, :state)",
            id=ids[key],
            city=ids["city"],
            slug=slug,
            position=position,
            state=state,
        )
    _execute(
        "INSERT INTO catalog_categories (id, slug, name_ru, name_kk, name_en, state) "
        "VALUES (:id, 'test-reader-category', 'Хобби', 'Хобби-kk', 'Hobby', 'archived')",
        id=ids["category"],
    )
    try:
        yield ids
    finally:
        _execute("DELETE FROM catalog_districts WHERE city_id = :city", city=ids["city"])
        _execute("DELETE FROM catalog_cities WHERE id = :city", city=ids["city"])
        _execute("DELETE FROM catalog_categories WHERE id = :id", id=ids["category"])


def test_archived_rows_resolve_with_is_active_false(synthetic_rows: dict[str, UUID]) -> None:
    city = _read(lambda reader: reader.get_cities([synthetic_rows["city"]], "kk"))
    category = _read(lambda reader: reader.get_categories([synthetic_rows["category"]], "en"))
    district = _read(lambda reader: reader.get_districts([synthetic_rows["archived"]], "ru"))

    assert city[synthetic_rows["city"]].is_active is False
    assert city[synthetic_rows["city"]].name == "Қала"
    assert category[synthetic_rows["category"]].is_active is False
    assert district[synthetic_rows["archived"]].is_active is False
    assert _read(lambda reader: reader.get_default_city_id()) == ALMATY_ID


def test_a_border_point_goes_to_the_lowest_position_then_slug(
    synthetic_rows: dict[str, UUID],
) -> None:
    city = synthetic_rows["city"]

    border = _read(lambda reader: reader.resolve_district(city, 10.5, 10.75))
    only_first = _read(lambda reader: reader.resolve_district(city, 10.5, 10.25))
    only_second = _read(lambda reader: reader.resolve_district(city, 10.5, 11.25))

    # The archived district covers the border too but is ignored; "a-second" sorts before
    # "b-first" at the same position.
    assert border == synthetic_rows["second"]
    assert only_first == synthetic_rows["first"]
    assert only_second == synthetic_rows["second"]
