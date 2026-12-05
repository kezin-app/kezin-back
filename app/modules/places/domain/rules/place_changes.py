"""What an update changes, by field name (`places.place.updated` `changed_fields`; BRQ-04 A20).

Pure. Stored values and the new draft are compared after the same normalization, so a language
left blank, a map with an empty text and the order of categories never count as a change.
"""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from app.modules.places.domain.entities import HoursException, PlaceDraft, PlacePhoto, PlaceRecord
from app.modules.places.domain.rules.localized_text import clean_text
from app.modules.places.domain.rules.opening_hours import WEEKDAY_KEYS

HOURS_FIELDS = frozenset({"opening_hours", "hours_exceptions", "access"})


def _hours(raw: Mapping[str, Any] | None) -> dict[str, list[tuple[str, str]]] | None:
    if not raw:
        return None
    return {
        key: sorted((item["opens"], item["closes"]) for item in raw.get(key) or ())
        for key in WEEKDAY_KEYS
    }


def _photos(photos: Sequence[PlacePhoto]) -> list[tuple[UUID, int, dict[str, str] | None]]:
    return [
        (photo.media_id, photo.position, clean_text(photo.alt_text))
        for photo in sorted(photos, key=lambda item: item.position)
    ]


def _exceptions(
    items: Sequence[HoursException],
) -> list[tuple[Any, bool, list[tuple[str, str]], dict[str, str] | None]]:
    return [
        (
            item.on_date,
            item.is_closed,
            sorted((f"{i.opens:%H:%M}", f"{i.closes:%H:%M}") for i in item.intervals),
            clean_text(item.note),
        )
        for item in sorted(items, key=lambda item: item.on_date)
    ]


def changed_fields(
    record: PlaceRecord,
    exceptions: Sequence[HoursException],
    photos: Sequence[PlacePhoto],
    category_ids: Sequence[UUID],
    draft: PlaceDraft,
) -> tuple[str, ...]:
    """The names of the fields whose value differs, in a fixed order."""
    checks: tuple[tuple[str, Any, Any], ...] = (
        ("city_id", record.city_id, draft.city_id),
        ("district_id", record.district_id, draft.district_id),
        ("kind", record.kind, draft.kind),
        ("subtype", record.subtype, draft.subtype),
        (
            "names",
            (record.name_ru, record.name_kk, record.name_en),
            (draft.name_ru, draft.name_kk, draft.name_en),
        ),
        (
            "short_description",
            clean_text(record.short_description),
            clean_text(draft.short_description),
        ),
        ("description", clean_text(record.description), clean_text(draft.description)),
        ("address", record.address, draft.address),
        (
            "point",
            (round(record.lat, 6), round(record.lng, 6)),
            (round(draft.lat, 6), round(draft.lng, 6)),
        ),
        ("opening_hours", _hours(record.opening_hours), _hours(draft.opening_hours)),
        ("hours_exceptions", _exceptions(exceptions), _exceptions(draft.hours_exceptions)),
        (
            "access",
            (
                clean_text(record.access_season_text),
                record.access_season_start,
                record.access_season_end,
                clean_text(record.access_entry_text),
                record.access_pass_required,
            ),
            (
                clean_text(draft.access_season_text),
                draft.access_season_start,
                draft.access_season_end,
                clean_text(draft.access_entry_text),
                draft.access_pass_required,
            ),
        ),
        ("how_to_get", clean_text(record.how_to_get), clean_text(draft.how_to_get)),
        ("tips", clean_text(record.tips), clean_text(draft.tips)),
        ("photos", _photos(photos), _photos(draft.photos)),
        ("category_ids", sorted(category_ids), sorted(draft.category_ids)),
    )
    return tuple(name for name, stored, new in checks if stored != new)


def hours_changed(fields: Sequence[str]) -> bool:
    """Hours, exceptions or access rules changed: events must re-check upcoming events (A20)."""
    return any(name in HOURS_FIELDS for name in fields)
