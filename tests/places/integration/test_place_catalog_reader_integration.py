"""`PlacesPlaceCatalogReader` over the migrated places tables (story 11-2): every method of the
port, archived places, the `ru` fallback, hours exceptions, after-midnight tails and seasons."""

from collections.abc import Callable
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.place_catalog import (
    PlaceAvailabilityStatus,
    PlaceNotFound,
    TimeIntervalValue,
)
from app.modules.places.public.place_catalog_reader import PlacesPlaceCatalogReader
from tests.factories.places import (
    localized,
    make_exception,
    make_photo,
    seed_place,
)
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

# Asia/Almaty is UTC+5 all year since 2024.
MONDAY = date(2026, 12, 7)


def _utc(day: int, hour: int, minute: int = 0) -> datetime:
    """A local Almaty time on 2026-12-`day` as an aware UTC instant."""
    return (
        datetime(2026, 12, day, hour - 5, minute, tzinfo=UTC)
        if hour >= 5
        else datetime(2026, 12, day - 1, hour + 19, minute, tzinfo=UTC)
    )


def _read(call: Callable[[PlacesPlaceCatalogReader], Any]) -> Any:
    async def operation(session: Any) -> Any:
        return await call(PlacesPlaceCatalogReader(session))

    return run_db_operation(operation)


def _seed(**kwargs: Any) -> UUID:
    async def operation(session: Any) -> UUID:
        place = await seed_place(session, **kwargs)
        place_id: UUID = place.id
        await session.commit()
        return place_id

    return run_db_operation(operation)


def test_get_places_returns_summaries_with_the_cover_and_the_archived_flag() -> None:
    media_id = uuid4()
    active = _seed(
        name_ru="Кофейня",
        name_kk="",
        name_en="Coffee",
        photos=[
            make_photo(uuid4(), 0, media_id=media_id, alt_text={"ru": "Фото", "kk": "", "en": ""}),
            make_photo(uuid4(), 1),
        ],
    )
    archived = _seed(kind="nature", state="archived")

    places = _read(lambda reader: reader.get_places([active, archived, uuid4()], "kk"))

    assert set(places) == {active, archived}
    summary = places[active]
    assert summary.name == "Кофейня"
    assert summary.kind == "venue"
    assert summary.kind_label == "Мекеме · кафе"
    assert summary.cover_media_id == media_id
    assert summary.cover_alt_text == "Фото"
    assert (summary.lat, summary.lng) == pytest.approx((43.2567, 76.9286))
    assert summary.is_archived is False
    assert places[archived].is_archived is True
    assert places[archived].cover_media_id is None


def test_get_places_of_nothing_is_empty_and_en_names_are_localized() -> None:
    place_id = _seed(name_en="Coffee")

    assert _read(lambda reader: reader.get_places([], "ru")) == {}
    assert _read(lambda reader: reader.get_places([place_id], "en"))[place_id].name == "Coffee"
    assert _read(lambda reader: reader.get_places([place_id], "de"))[place_id].name == "Место"


def test_a_venue_day_has_its_intervals_an_exception_and_the_check_date() -> None:
    place_id = _seed(
        exceptions=[
            make_exception(
                uuid4(), date(2026, 12, 8), note={"ru": "Праздник", "kk": "", "en": "Holiday"}
            )
        ],
    )

    monday = _read(lambda reader: reader.get_day_hours(place_id, MONDAY, "ru"))
    tuesday = _read(lambda reader: reader.get_day_hours(place_id, date(2026, 12, 8), "en"))

    assert monday.intervals == (TimeIntervalValue(time(10, 0), time(22, 0)),)
    assert monday.is_closed is False
    assert monday.checked_at == date(2026, 11, 20)
    assert tuesday.is_closed is True
    assert tuesday.intervals == ()
    assert tuesday.access_note == "Holiday"


def test_an_after_midnight_tail_belongs_to_the_next_date() -> None:
    place_id = _seed(
        opening_hours={"monday": [{"opens": "20:00", "closes": "02:00"}]},
    )

    tuesday = _read(lambda reader: reader.get_day_hours(place_id, date(2026, 12, 8), "ru"))

    assert tuesday.intervals == (TimeIntervalValue(time(0, 0), time(2, 0)),)


def test_a_nature_day_is_closed_outside_the_season_and_carries_the_note() -> None:
    place_id = _seed(kind="nature", access_season_text=localized("С мая по октябрь"))

    summer = _read(lambda reader: reader.get_day_hours(place_id, date(2026, 7, 1), "ru"))
    winter = _read(lambda reader: reader.get_day_hours(place_id, date(2026, 12, 1), "ru"))

    assert (summer.is_closed, summer.intervals) == (False, ())
    assert winter.is_closed is True
    assert winter.access_note == "С мая по октябрь"


def test_an_unknown_place_raises_place_not_found() -> None:
    with pytest.raises(PlaceNotFound):
        _read(lambda reader: reader.get_day_hours(uuid4(), MONDAY, "ru"))
    with pytest.raises(PlaceNotFound):
        _read(lambda reader: reader.check_availability(uuid4(), _utc(7, 12), _utc(7, 13)))


def test_a_venue_is_open_inside_hours_and_closed_outside_or_on_an_exception() -> None:
    place_id = _seed(exceptions=[make_exception(uuid4(), date(2026, 12, 8))])

    inside = _read(lambda reader: reader.check_availability(place_id, _utc(7, 12), _utc(7, 14)))
    late = _read(lambda reader: reader.check_availability(place_id, _utc(7, 21), _utc(7, 23)))
    holiday = _read(lambda reader: reader.check_availability(place_id, _utc(8, 12), _utc(8, 14)))

    assert inside is PlaceAvailabilityStatus.OPEN
    assert late is PlaceAvailabilityStatus.CLOSED
    assert holiday is PlaceAvailabilityStatus.CLOSED


def test_a_venue_without_hours_is_unknown_and_an_archived_place_is_answered() -> None:
    no_hours = _seed(opening_hours=None)
    archived = _seed(state="archived")

    unknown = _read(lambda reader: reader.check_availability(no_hours, _utc(7, 12), _utc(7, 14)))
    answered = _read(lambda reader: reader.check_availability(archived, _utc(7, 12), _utc(7, 14)))

    assert unknown is PlaceAvailabilityStatus.UNKNOWN
    assert answered is PlaceAvailabilityStatus.OPEN


def test_a_nature_place_is_closed_for_the_season_or_unknown_without_a_window() -> None:
    seasonal = _seed(kind="nature")
    no_window = _seed(kind="nature", access_season_start=None, access_season_end=None)
    summer = datetime(2026, 7, 1, 5, tzinfo=UTC)

    in_season = _read(
        lambda reader: reader.check_availability(seasonal, summer, summer.replace(hour=9))
    )
    off_season = _read(lambda reader: reader.check_availability(seasonal, _utc(7, 12), _utc(7, 14)))
    unknown = _read(lambda reader: reader.check_availability(no_window, _utc(7, 12), _utc(7, 14)))

    assert in_season is PlaceAvailabilityStatus.OPEN
    assert off_season is PlaceAvailabilityStatus.CLOSED_FOR_SEASON
    assert unknown is PlaceAvailabilityStatus.UNKNOWN


def test_an_interval_must_be_positive_and_aware() -> None:
    place_id = _seed()

    with pytest.raises(ValueError):
        _read(lambda reader: reader.check_availability(place_id, _utc(7, 14), _utc(7, 12)))
    with pytest.raises(ValueError):
        _read(
            lambda reader: reader.check_availability(
                place_id, datetime(2026, 12, 7, 12), datetime(2026, 12, 7, 14)
            )
        )
