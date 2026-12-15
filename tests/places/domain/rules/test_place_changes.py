from dataclasses import replace
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import uuid4

from app.modules.places.domain.entities import (
    HoursException,
    Interval,
    PlaceDraft,
    PlacePhoto,
    PlaceRecord,
)
from app.modules.places.domain.rules.checked_at import next_checked_at
from app.modules.places.domain.rules.place_changes import changed_fields, hours_changed

CITY, MEDIA, CATEGORY = uuid4(), uuid4(), uuid4()
HOURS = {"monday": [{"opens": "10:00", "closes": "22:00"}]}
NEW_YEAR = HoursException(date(2026, 12, 31), True, (), {"ru": "Праздник", "kk": ""})
PHOTO = PlacePhoto(MEDIA, {"ru": "Фото", "kk": "", "en": ""}, 0)


def _record() -> PlaceRecord:
    return PlaceRecord(
        id=uuid4(),
        city_id=CITY,
        district_id=None,
        kind="venue",
        subtype="cafe",
        name_ru="Кофейня",
        name_kk="Кофейня",
        name_en="Cafe",
        short_description={"ru": "Коротко", "kk": "", "en": ""},
        description=None,
        address="Abay 1",
        lat=43.25,
        lng=76.92,
        opening_hours=HOURS,
        access_season_text=None,
        access_season_start=None,
        access_season_end=None,
        access_entry_text=None,
        access_pass_required=False,
        how_to_get=None,
        tips=None,
        checked_at=date(2026, 1, 1),
        state="active",
        updated_at=datetime(2026, 11, 1, tzinfo=UTC),
    )


def _draft(**overrides: Any) -> PlaceDraft:
    values: dict[str, Any] = {
        "city_id": CITY,
        "district_id": None,
        "kind": "venue",
        "subtype": "cafe",
        "name_ru": "Кофейня",
        "name_kk": "Кофейня",
        "name_en": "Cafe",
        "short_description": {"ru": "Коротко"},
        "description": None,
        "address": "Abay 1",
        "lat": 43.25,
        "lng": 76.92,
        "opening_hours": {
            day: HOURS.get(day, [])
            for day in (
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            )
        },
        "hours_exceptions": (replace(NEW_YEAR, note={"ru": "Праздник"}),),
        "has_access": False,
        "access_season_text": None,
        "access_season_start": None,
        "access_season_end": None,
        "access_entry_text": None,
        "access_pass_required": False,
        "how_to_get": None,
        "tips": None,
        "photos": (PlacePhoto(MEDIA, {"ru": "Фото"}, 0),),
        "category_ids": (CATEGORY,),
        "confirm_checked": False,
    }
    values.update(overrides)
    return PlaceDraft(**values)


def _changes(draft: PlaceDraft) -> tuple[str, ...]:
    return changed_fields(_record(), [NEW_YEAR], [PHOTO], [CATEGORY], draft)


def test_the_same_values_after_normalization_change_nothing() -> None:
    assert _changes(_draft()) == ()


def test_each_changed_field_is_named_and_hours_changes_are_flagged() -> None:
    other_hours = {**_draft().opening_hours, "tuesday": [{"opens": "09:00", "closes": "18:00"}]}  # type: ignore[dict-item]
    late = HoursException(date(2026, 12, 31), False, (Interval(time(12), time(16)),), None)

    fields = _changes(
        _draft(
            name_en="Coffee",
            opening_hours=other_hours,
            hours_exceptions=(late,),
            photos=(PlacePhoto(uuid4(), {"ru": "Фото"}, 0),),
            category_ids=(),
        )
    )

    assert fields == ("names", "opening_hours", "hours_exceptions", "photos", "category_ids")
    assert hours_changed(fields)
    assert not hours_changed(("names", "photos"))


def test_checked_at_moves_to_today_only_on_hours_changes_or_a_confirmation() -> None:
    stored, today = date(2026, 1, 1), date(2026, 12, 1)

    assert next_checked_at(stored, today, hours_changed=False, confirm_checked=False) == stored
    assert next_checked_at(stored, today, hours_changed=True, confirm_checked=False) == today
    assert next_checked_at(None, today, hours_changed=False, confirm_checked=True) == today
