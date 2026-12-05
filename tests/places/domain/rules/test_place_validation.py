from datetime import date, time
from typing import Any
from uuid import uuid4

import pytest

from app.modules.places.domain.entities import HoursException, Interval, PlaceDraft, PlacePhoto
from app.modules.places.domain.exceptions import (
    PlaceHoursInvalidError,
    PlaceKindFieldsInvalidError,
    PlacePhotoAltTextRequiredError,
    PlacePhotoInvalidError,
)
from app.modules.places.domain.rules.place_validation import (
    validate_hours,
    validate_kind_fields,
    validate_photos,
)

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _hours(**days: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    return {day: days.get(day, []) for day in DAYS}


def _draft(**overrides: Any) -> PlaceDraft:
    values: dict[str, Any] = {
        "city_id": uuid4(),
        "district_id": None,
        "kind": "venue",
        "subtype": "cafe",
        "name_ru": "Кофейня",
        "name_kk": "Кофейня",
        "name_en": "Cafe",
        "short_description": None,
        "description": None,
        "address": "Abay 1",
        "lat": 43.25,
        "lng": 76.92,
        "opening_hours": _hours(monday=[{"opens": "10:00", "closes": "22:00"}]),
        "hours_exceptions": (),
        "has_access": False,
        "access_season_text": None,
        "access_season_start": None,
        "access_season_end": None,
        "access_entry_text": None,
        "access_pass_required": False,
        "how_to_get": None,
        "tips": None,
        "photos": (),
        "category_ids": (),
        "confirm_checked": False,
    }
    values.update(overrides)
    return PlaceDraft(**values)


def _nature(**overrides: Any) -> PlaceDraft:
    values: dict[str, Any] = {
        "kind": "nature",
        "subtype": "park",
        "opening_hours": None,
        "has_access": True,
    }
    return _draft(**{**values, **overrides})


def test_a_venue_needs_hours_and_no_access_rules() -> None:
    validate_kind_fields(_draft())
    with pytest.raises(PlaceKindFieldsInvalidError):
        validate_kind_fields(_draft(opening_hours=None))
    with pytest.raises(PlaceKindFieldsInvalidError):
        validate_kind_fields(_draft(has_access=True))


def test_a_nature_place_needs_access_rules_and_no_hours_or_exceptions() -> None:
    validate_kind_fields(_nature())
    with pytest.raises(PlaceKindFieldsInvalidError):
        validate_kind_fields(_draft(kind="nature", opening_hours=None))
    with pytest.raises(PlaceKindFieldsInvalidError):
        validate_kind_fields(_nature(opening_hours=_hours()))
    closed = HoursException(date(2026, 12, 31), True, (), None)
    with pytest.raises(PlaceKindFieldsInvalidError):
        validate_kind_fields(_nature(hours_exceptions=(closed,)))


@pytest.mark.parametrize(
    "intervals",
    [
        [{"opens": "10:00", "closes": "22:00"}, {"opens": "12:00", "closes": "14:00"}],
        [
            {"opens": "10:00", "closes": "13:00"},
            {"opens": "20:00", "closes": "02:00"},
            {"opens": "22:00", "closes": "23:00"},
        ],
        [{"opens": "00:00", "closes": "00:00"}, {"opens": "10:00", "closes": "12:00"}],
        [{"opens": "09:00", "closes": "09:00"}],
    ],
)
def test_overlapping_or_mistyped_intervals_are_refused(intervals: list[dict[str, str]]) -> None:
    with pytest.raises(PlaceHoursInvalidError):
        validate_hours(_draft(opening_hours=_hours(friday=intervals)))


def test_a_full_day_an_after_midnight_tail_and_split_hours_are_stored() -> None:
    validate_hours(_draft(opening_hours=_hours(monday=[{"opens": "00:00", "closes": "00:00"}])))
    validate_hours(
        _draft(
            opening_hours=_hours(
                friday=[
                    {"opens": "10:00", "closes": "14:00"},
                    {"opens": "18:00", "closes": "03:00"},
                ]
            )
        )
    )


def test_an_exception_is_closed_without_intervals_or_open_with_some_and_dates_are_unique() -> None:
    day = date(2026, 12, 31)
    interval = (Interval(time(12, 0), time(18, 0)),)
    validate_hours(_draft(hours_exceptions=(HoursException(day, False, interval, None),)))
    for bad in (
        (HoursException(day, True, interval, None),),
        (HoursException(day, False, (), None),),
        (HoursException(day, True, (), None), HoursException(day, True, (), None)),
    ):
        with pytest.raises(PlaceHoursInvalidError):
            validate_hours(_draft(hours_exceptions=bad))


@pytest.mark.parametrize(
    ("start", "end", "valid"),
    [
        ("11-01", "03-31", True),
        ("02-29", "03-01", True),
        ("05-01", None, False),
        (None, "05-01", False),
        ("02-30", "03-01", False),
        ("04-31", "05-01", False),
    ],
)
def test_a_season_window_has_both_real_bounds_or_none(
    start: str | None, end: str | None, valid: bool
) -> None:
    draft = _nature(access_season_start=start, access_season_end=end)

    if valid:
        validate_hours(draft)
    else:
        with pytest.raises(PlaceHoursInvalidError):
            validate_hours(draft)


def test_photos_are_at_most_ten_unique_and_have_a_russian_alt_text() -> None:
    def photo(position: int, alt: str = "Фото", media_id: Any = None) -> PlacePhoto:
        return PlacePhoto(media_id or uuid4(), {"ru": alt}, position)

    validate_photos(_draft(photos=tuple(photo(i) for i in range(10))))
    shared = uuid4()
    with pytest.raises(PlacePhotoInvalidError):
        validate_photos(_draft(photos=(photo(0, media_id=shared), photo(1, media_id=shared))))
    with pytest.raises(PlacePhotoInvalidError):
        validate_photos(_draft(photos=tuple(photo(i) for i in range(11))))
    with pytest.raises(PlacePhotoAltTextRequiredError):
        validate_photos(_draft(photos=(photo(0, alt="  "),)))
