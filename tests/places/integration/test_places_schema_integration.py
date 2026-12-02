"""The places tables over PostgreSQL: columns, checks, indexes and keys (`places.md` §2;
BRQ-04 4.6, 4.7, R13, R14)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.factories.places import (
    localized,
    make_exception,
    make_photo,
    make_place,
    seed_place,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _rows(session_maker: SessionMaker, statement: str, **parameters: Any) -> list[Any]:
    async with session_maker() as session:
        return list((await session.execute(text(statement), parameters)).all())


async def _refused(session_maker: SessionMaker, model: Any, constraint: str) -> None:
    async with session_maker() as session:
        session.add(model)
        with pytest.raises(IntegrityError) as raised:
            await session.flush()
        await session.rollback()
    assert constraint in str(raised.value)


@_async_test
async def test_the_places_tables_have_their_indexes(
    integration_session_maker: SessionMaker,
) -> None:
    indexes = {
        row[0]
        for row in await _rows(
            integration_session_maker,
            "SELECT indexname FROM pg_indexes WHERE tablename = 'places'",
        )
    }

    assert indexes == {
        "pk_places",
        "ix_places_city_state_kind",
        "ix_places_point",
        "ix_places_search_text_trgm",
        "ix_places_state_checked_at",
    }


@_async_test
async def test_a_venue_and_a_nature_place_are_stored_and_search_text_is_generated(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        venue = await seed_place(session, name_ru="Кофейня", name_en="Coffee", name_kk="Кафе")
        nature = await seed_place(session, kind="nature")
        await session.commit()

    rows = await _rows(
        integration_session_maker,
        "SELECT search_text, access_pass_required, state FROM places WHERE id = :id",
        id=venue.id,
    )
    assert rows[0].search_text == "кофейня кафе coffee"
    assert rows[0].access_pass_required is False
    assert rows[0].state == "active"
    assert nature.access_season_start == "05-01"


@_async_test
async def test_a_bad_kind_subtype_state_or_season_bound_is_refused(
    integration_session_maker: SessionMaker,
) -> None:
    await _refused(integration_session_maker, make_place(kind="shop"), "ck_places_kind")
    await _refused(integration_session_maker, make_place(subtype="bar"), "ck_places_subtype")
    await _refused(integration_session_maker, make_place(state="deleted"), "ck_places_state")
    await _refused(
        integration_session_maker,
        make_place(kind="nature", access_season_start="13-01"),
        "ck_places_access_season_start",
    )
    await _refused(
        integration_session_maker,
        make_place(kind="nature", access_season_end="1-31"),
        "ck_places_access_season_end",
    )


@_async_test
async def test_children_are_unique_per_place_and_cascade_on_delete(
    integration_session_maker: SessionMaker,
) -> None:
    category_id = uuid4()
    async with integration_session_maker() as session:
        place = await seed_place(
            session,
            categories=[category_id],
            photos=[make_photo(uuid4(), 0), make_photo(uuid4(), 1)],
            exceptions=[make_exception(uuid4(), date(2026, 12, 31))],
        )
        place_id = place.id
        await session.commit()

    await _refused(
        integration_session_maker,
        make_exception(place_id, date(2026, 12, 31)),
        "uq_place_hours_exceptions_place_id",
    )
    await _refused(integration_session_maker, make_photo(place_id, 1), "uq_place_photos_place_id")
    await _refused(integration_session_maker, make_photo(place_id, 10), "ck_place_photos_position")
    async with integration_session_maker() as session:
        await session.execute(text("DELETE FROM places WHERE id = :id"), {"id": place_id})
        await session.commit()
    for table in ("place_photos", "place_hours_exceptions", "place_categories"):
        count = await _rows(
            integration_session_maker,
            f"SELECT count(*) AS n FROM {table} WHERE place_id = :id",  # noqa: S608
            id=place_id,
        )
        assert count[0].n == 0


@_async_test
async def test_alt_text_is_stored_as_a_localized_map(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        place = await seed_place(session, photos=[make_photo(uuid4(), 0)])
        await session.commit()

    rows = await _rows(
        integration_session_maker,
        "SELECT alt_text FROM place_photos WHERE place_id = :id",
        id=place.id,
    )
    assert rows[0].alt_text == localized("Photo")
