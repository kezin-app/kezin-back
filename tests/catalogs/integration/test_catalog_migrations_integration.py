"""The catalogs revisions on an empty database: schema, constraints and seed data (story 4-1)."""

import asyncio
import importlib.util
import json
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import pytest
from alembic import command
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, make_url, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.migration_helpers import alembic_config

pytestmark = pytest.mark.integration

SEED_DIR = Path(__file__).resolve().parents[3] / "seed" / "catalogs"
ALMATY_ID = "2a28dc09-fb56-53ec-ad97-5bca5d84256a"
SCHEMA_REVISION = "0014_catalogs_schema"
BEFORE_CATALOGS = "0013_users_template_retirement"
LAST_CATALOG_REVISION = "0016_catalogs_seed_categories"
CATALOG_TABLES = {"catalog_categories", "catalog_cities", "catalog_districts"}
_POINT = "CAST(ST_SetSRID(ST_MakePoint(76.9, 43.2), 4326) AS geography)"
_BBOX = "CAST(ST_MakeEnvelope(76.7, 43.0, 77.1, 43.4, 4326) AS geography)"
_SQUARE = "CAST(ST_Multi(ST_MakeEnvelope(76.8, 43.1, 77.0, 43.3, 4326)) AS geography)"


def _run(database_url: str, statement: str) -> list[Any]:
    async def scenario() -> list[Any]:
        engine = create_async_engine(database_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(text(statement))
                return list(result.scalars()) if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _rejected(database_url: str, statement: str) -> str:
    with pytest.raises(DBAPIError) as raised:
        _run(database_url, statement)
    return str(raised.value.orig)


def _city_insert(slug: str, *, is_default: bool = False, name_ru: str = "Город") -> str:
    return (
        "INSERT INTO catalog_cities (id, slug, name_ru, name_kk, name_en, center, bbox, "
        f"is_default) VALUES (gen_random_uuid(), '{slug}', '{name_ru}', 'Қала', 'City', "
        f"{_POINT}, {_BBOX}, {str(is_default).lower()})"
    )


def _district_insert(slug: str, *, city_id: str = ALMATY_ID) -> str:
    return (
        "INSERT INTO catalog_districts (id, city_id, slug, name_ru, name_kk, name_en, boundary, "
        f"center) VALUES (gen_random_uuid(), '{city_id}', '{slug}', 'Район', 'Аудан', 'District', "
        f"{_SQUARE}, {_POINT})"
    )


def _category_insert(slug: str, *, state: str = "active") -> str:
    return (
        "INSERT INTO catalog_categories (id, slug, name_ru, name_kk, name_en, state) VALUES "
        f"(gen_random_uuid(), '{slug}', 'Имя', 'Аты', 'Name', '{state}')"
    )


@pytest.fixture(scope="module")
def migrated_database_url(integration_settings: Any) -> Generator[str]:
    maintenance_url = integration_settings.database_url_async
    database_name = f"{integration_settings.database_name}_catalogs"
    _run(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
    _run(maintenance_url, f'CREATE DATABASE "{database_name}"')
    url = (
        make_url(maintenance_url).set(database=database_name).render_as_string(hide_password=False)
    )
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        _run(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')


def test_the_seeded_city_is_almaty_with_the_fixed_id(migrated_database_url: str) -> None:
    city = json.loads((SEED_DIR / "city.json").read_text(encoding="utf-8"))

    assert uuid5(NAMESPACE_URL, "kezin:catalogs:city:almaty") == uuid5(
        NAMESPACE_URL, f"kezin:catalogs:city:{city['slug']}"
    )
    rows = _run(
        migrated_database_url,
        "SELECT concat_ws('|', id, slug, name_ru, name_kk, name_en, is_default, position, state, "
        "ST_X(center::geometry), ST_Y(center::geometry)) FROM catalog_cities",
    )
    assert rows == [
        "|".join(
            [
                ALMATY_ID,
                "almaty",
                city["names"]["ru"],
                city["names"]["kk"],
                city["names"]["en"],
                "t",
                "0",
                "active",
                str(city["center"][0]),
                str(city["center"][1]),
            ]
        )
    ]


def test_the_city_bbox_is_the_seed_envelope(migrated_database_url: str) -> None:
    city = json.loads((SEED_DIR / "city.json").read_text(encoding="utf-8"))

    bounds = _run(
        migrated_database_url,
        "SELECT concat_ws(',', ST_XMin(bbox::geometry), ST_YMin(bbox::geometry), "
        "ST_XMax(bbox::geometry), ST_YMax(bbox::geometry)) FROM catalog_cities",
    )

    assert bounds == [",".join(str(value) for value in city["bbox"])]


def test_the_seeded_districts_follow_the_geojson_file(migrated_database_url: str) -> None:
    features = json.loads((SEED_DIR / "districts.geojson").read_text(encoding="utf-8"))["features"]
    expected = sorted(
        (
            str(uuid5(NAMESPACE_URL, f"kezin:catalogs:district:{f['properties']['slug']}")),
            f["properties"]["slug"],
            f["properties"]["names"]["en"],
            str(f["properties"]["position"]),
        )
        for f in features
    )

    rows = _run(
        migrated_database_url,
        "SELECT concat_ws('|', id, slug, name_en, position) FROM catalog_districts ORDER BY id",
    )

    assert len(features) == 8
    assert sorted(tuple(row.split("|")) for row in rows) == expected
    assert _run(
        migrated_database_url,
        f"SELECT count(*) FROM catalog_districts WHERE city_id = '{ALMATY_ID}' "
        "AND state = 'active'",
    ) == [8]


def test_every_district_boundary_is_a_multipolygon_that_covers_its_centre(
    migrated_database_url: str,
) -> None:
    assert _run(
        migrated_database_url,
        "SELECT DISTINCT GeometryType(boundary::geometry) FROM catalog_districts",
    ) == ["MULTIPOLYGON"]
    assert _run(
        migrated_database_url,
        "SELECT count(*) FROM catalog_districts WHERE NOT ST_Covers(boundary, center)",
    ) == [0]


def test_the_categories_table_holds_the_categories_file(migrated_database_url: str) -> None:
    categories = json.loads((SEED_DIR / "categories.json").read_text(encoding="utf-8"))

    slugs = _run(migrated_database_url, "SELECT slug FROM catalog_categories")

    assert sorted(slugs) == sorted(category["slug"] for category in categories)


def test_rerunning_the_data_revisions_changes_nothing(migrated_database_url: str) -> None:
    config = alembic_config(migrated_database_url)
    counts = "SELECT (SELECT count(*) FROM catalog_cities) * 100 + (SELECT count(*) FROM catalog_districts)"
    before = _run(migrated_database_url, counts)

    command.stamp(config, SCHEMA_REVISION)
    command.upgrade(config, LAST_CATALOG_REVISION)
    # Later epics' revisions were applied before the stamp and are still in place.
    command.stamp(config, "head")

    assert _run(migrated_database_url, counts) == before == [108]


def test_a_second_default_city_is_rejected(migrated_database_url: str) -> None:
    message = _rejected(migrated_database_url, _city_insert("astana", is_default=True))

    assert "uq_catalog_cities_is_default" in message


def test_a_non_default_city_is_accepted_and_a_duplicate_slug_is_not(
    migrated_database_url: str,
) -> None:
    _run(migrated_database_url, _city_insert("shymkent"))
    try:
        assert "uq_catalog_cities_slug" in _rejected(
            migrated_database_url, _city_insert("shymkent")
        )
    finally:
        _run(migrated_database_url, "DELETE FROM catalog_cities WHERE slug = 'shymkent'")


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        (_city_insert("Bad_Slug"), "ck_catalog_cities_slug"),
        (_city_insert("trailing-", is_default=False), "ck_catalog_cities_slug"),
        (_city_insert("empty-name", name_ru=""), "ck_catalog_cities_names"),
        (_category_insert("Upper"), "ck_catalog_categories_slug"),
        (_category_insert("fine", state="deleted"), "ck_catalog_categories_state"),
        (_district_insert("Bad Slug"), "ck_catalog_districts_slug"),
    ],
)
def test_checks_reject_malformed_rows(
    migrated_database_url: str, statement: str, constraint: str
) -> None:
    assert constraint in _rejected(migrated_database_url, statement)


def test_a_district_slug_is_unique_inside_a_city_and_needs_an_existing_city(
    migrated_database_url: str,
) -> None:
    existing = _run(migrated_database_url, "SELECT slug FROM catalog_districts LIMIT 1")[0]

    assert "uq_catalog_districts_city_id_slug" in _rejected(
        migrated_database_url, _district_insert(existing)
    )
    assert "fk_catalog_districts_city_id_catalog_cities" in _rejected(
        migrated_database_url,
        _district_insert("orphan", city_id="00000000-0000-0000-0000-000000000000"),
    )


def test_the_indexes_of_the_contract_exist(migrated_database_url: str) -> None:
    indexes = _run(
        migrated_database_url,
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
        "AND tablename LIKE 'catalog\\_%'",
    )

    assert {
        "ix_catalog_categories_state_position",
        "ix_catalog_cities_state_position",
        "uq_catalog_cities_is_default",
        "ix_catalog_districts_boundary",
        "ix_catalog_districts_city_id_state",
    } <= set(indexes)
    assert _run(
        migrated_database_url,
        "SELECT am.amname FROM pg_class c JOIN pg_am am ON am.oid = c.relam "
        "WHERE c.relname = 'ix_catalog_districts_boundary'",
    ) == ["gist"]


def test_downgrading_the_catalogs_revisions_removes_their_tables_and_rows(
    migrated_database_url: str,
) -> None:
    config = alembic_config(migrated_database_url)

    try:
        command.downgrade(config, SCHEMA_REVISION)
        assert _run(migrated_database_url, "SELECT count(*) FROM catalog_cities") == [0]
        assert _run(migrated_database_url, "SELECT count(*) FROM catalog_districts") == [0]

        command.downgrade(config, BEFORE_CATALOGS)
        tables = _run(
            migrated_database_url, "SELECT tablename FROM pg_tables WHERE schemaname='public'"
        )
        assert CATALOG_TABLES.isdisjoint(tables)

        command.upgrade(config, "head")
    finally:
        command.upgrade(config, "head")
    ids = _run(migrated_database_url, "SELECT id FROM catalog_cities")
    assert [str(city_id) for city_id in ids] == [ALMATY_ID]


def test_the_categories_revision_loads_inserts_and_removes_the_rows_of_its_file(
    migrated_database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_file = tmp_path / "categories.json"
    seed_file.write_text(
        json.dumps(
            [
                {
                    "slug": "chess",
                    "position": 2,
                    "names": {"ru": "Шахматы", "kk": "Шахмат", "en": "Chess"},
                },
                {
                    "slug": "hiking",
                    "position": 1,
                    "names": {"ru": "Походы", "kk": "Жорық", "en": "Hiking"},
                },
            ]
        ),
        encoding="utf-8",
    )
    module = _categories_revision()
    monkeypatch.setattr(module, "SEED_FILE", seed_file)
    row = (
        "SELECT concat_ws('|', id, name_ru, name_kk, name_en, position, state) "
        "FROM catalog_categories WHERE slug = 'hiking'"
    )

    count = "SELECT count(*) FROM catalog_categories"
    [seeded_count] = _run(migrated_database_url, count)
    asyncio.run(_apply(migrated_database_url, module.upgrade))
    asyncio.run(_apply(migrated_database_url, module.upgrade))
    try:
        assert _run(migrated_database_url, count) == [seeded_count + 2]
        expected_id = uuid5(NAMESPACE_URL, "kezin:catalogs:category:hiking")
        assert _run(migrated_database_url, row) == [f"{expected_id}|Походы|Жорық|Hiking|1|active"]
        asyncio.run(_apply(migrated_database_url, module.downgrade))
        assert _run(migrated_database_url, count) == [seeded_count]
    finally:
        _run(
            migrated_database_url,
            "DELETE FROM catalog_categories WHERE slug IN ('chess', 'hiking')",
        )


def _categories_revision() -> Any:
    path = SEED_DIR.parents[1] / "migrations" / "versions" / "0016_catalogs_seed_categories.py"
    spec = importlib.util.spec_from_file_location("catalogs_seed_categories_revision", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _apply(database_url: str, revision_step: Callable[[], None]) -> None:
    engine = create_async_engine(database_url, poolclass=NullPool)

    def run(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            revision_step()

    try:
        async with engine.begin() as connection:
            await connection.run_sync(run)
    finally:
        await engine.dispose()
