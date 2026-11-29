import asyncio
import json
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.core.dependencies import CATALOG_SEED_DIRECTORY
from app.modules.users.infrastructure.integrations.seed_catalog_reader import SeedCatalogReader

ALMATY_ID = UUID("2a28dc09-fb56-53ec-ad97-5bca5d84256a")


def _write_seed(directory: Path, categories: list[dict[str, object]]) -> None:
    city = {"slug": "almaty", "names": {"ru": "Алматы", "kk": "Алматы-kk", "en": "Almaty"}}
    (directory / "city.json").write_text(json.dumps(city), encoding="utf-8")
    (directory / "categories.json").write_text(json.dumps(categories), encoding="utf-8")


def test_the_default_city_is_almaty_with_its_fixed_id() -> None:
    reader = SeedCatalogReader(CATALOG_SEED_DIRECTORY)

    assert asyncio.run(reader.get_default_city_id()) == ALMATY_ID


def test_almaty_is_found_with_its_seed_name() -> None:
    reader = SeedCatalogReader(CATALOG_SEED_DIRECTORY)

    cities = asyncio.run(reader.get_cities([ALMATY_ID], "kk"))

    assert cities == {
        ALMATY_ID: CatalogItemValue(id=ALMATY_ID, name="Алматы", slug="almaty", is_active=True)
    }


def test_the_city_name_follows_the_requested_language(tmp_path: Path) -> None:
    _write_seed(tmp_path, [])
    reader = SeedCatalogReader(tmp_path)

    assert asyncio.run(reader.get_cities([ALMATY_ID], "kk"))[ALMATY_ID].name == "Алматы-kk"
    assert asyncio.run(reader.get_cities([ALMATY_ID], "en"))[ALMATY_ID].name == "Almaty"


def test_an_unsupported_language_falls_back_to_ru(tmp_path: Path) -> None:
    _write_seed(tmp_path, [])
    reader = SeedCatalogReader(tmp_path)

    assert asyncio.run(reader.get_cities([ALMATY_ID], "de"))[ALMATY_ID].name == "Алматы"


def test_an_unknown_city_is_absent_from_the_mapping() -> None:
    reader = SeedCatalogReader(CATALOG_SEED_DIRECTORY)

    assert asyncio.run(reader.get_cities([uuid4()], "ru")) == {}


def test_the_seed_has_no_categories_yet() -> None:
    reader = SeedCatalogReader(CATALOG_SEED_DIRECTORY)

    assert asyncio.run(reader.get_categories([uuid4()], "ru")) == {}


def test_a_seed_category_has_the_uuid5_id_of_its_slug(tmp_path: Path) -> None:
    hiking = {"slug": "hiking", "position": 1, "names": {"ru": "Походы", "kk": "", "en": "Hiking"}}
    _write_seed(tmp_path, [hiking])
    category_id = uuid5(NAMESPACE_URL, "kezin:catalogs:category:hiking")
    reader = SeedCatalogReader(tmp_path)

    categories = asyncio.run(reader.get_categories([category_id, uuid4()], "kk"))

    assert categories == {
        category_id: CatalogItemValue(id=category_id, name="Походы", slug="hiking", is_active=True)
    }


def test_the_seed_files_are_read_once(tmp_path: Path) -> None:
    _write_seed(tmp_path, [])
    reader = SeedCatalogReader(tmp_path)

    async def scenario() -> None:
        await reader.get_default_city_id()
        (tmp_path / "city.json").unlink()
        await reader.get_cities([ALMATY_ID], "ru")

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "call",
    [
        lambda reader: reader.get_districts([uuid4()], "ru"),
        lambda reader: reader.get_district_center(uuid4()),
        lambda reader: reader.resolve_district(ALMATY_ID, 43.2, 76.9),
    ],
)
def test_methods_users_does_not_call_name_the_catalogs_epic(call) -> None:
    with pytest.raises(NotImplementedError, match="catalogs epic"):
        asyncio.run(call(SeedCatalogReader(CATALOG_SEED_DIRECTORY)))


def test_the_seeded_city_has_its_bbox_for_geo() -> None:
    reader = SeedCatalogReader(CATALOG_SEED_DIRECTORY)

    bbox = asyncio.run(reader.get_city_bbox(ALMATY_ID))

    assert bbox == (76.742048, 43.032843, 77.166726, 43.403766)


def test_an_unknown_city_has_no_bbox() -> None:
    reader = SeedCatalogReader(CATALOG_SEED_DIRECTORY)

    assert asyncio.run(reader.get_city_bbox(uuid4())) is None


def test_a_seed_city_without_a_bbox_answers_none(tmp_path: Path) -> None:
    _write_seed(tmp_path, [])
    reader = SeedCatalogReader(tmp_path)

    assert asyncio.run(reader.get_city_bbox(ALMATY_ID)) is None
