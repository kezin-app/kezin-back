"""Rules a place draft must satisfy before it is stored (BRQ-04 4.7; Decision D-13).

Pure. The order of checks is the order of the design: kind fields, hours, then photos. Catalog
ids and media are checked by the use case, which needs the ports for them.
"""

from collections.abc import Sequence
from datetime import date, time

from app.modules.places.domain.entities import HoursException, Interval, PlaceDraft
from app.modules.places.domain.exceptions import (
    PlaceHoursInvalidError,
    PlaceKindFieldsInvalidError,
    PlacePhotoAltTextRequiredError,
    PlacePhotoInvalidError,
)
from app.modules.places.domain.rules.opening_hours import MIDNIGHT, WEEKDAY_KEYS, parse_intervals

MAX_PHOTOS = 10
_MINUTES_PER_DAY = 24 * 60


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def _span(interval: Interval) -> tuple[int, int]:
    """Minutes of the day the interval covers, counted to the end of its own day: an interval
    that ends after midnight (or equal opens and closes = 24 hours) runs to 24:00 here."""
    start = _minutes(interval.opens)
    end = _minutes(interval.closes)
    if end <= start:
        end = _MINUTES_PER_DAY
    return start, end


def intervals_overlap(intervals: Sequence[Interval]) -> bool:
    """Two intervals of one day that share time. An interval that runs past midnight is cut at
    midnight, the tail belongs to the next day."""
    spans = sorted(_span(item) for item in intervals)
    return any(spans[index][1] > spans[index + 1][0] for index in range(len(spans) - 1))


def _day_intervals_valid(intervals: Sequence[Interval]) -> bool:
    if any(item.opens == item.closes and item.opens != MIDNIGHT for item in intervals):
        # Equal values mean 24 hours; only `00:00`-`00:00` is a full day, any other pair is a
        # typing mistake.
        return False
    if any(item.opens == item.closes for item in intervals) and len(intervals) > 1:
        return False
    return not intervals_overlap(intervals)


def _valid_season_bound(value: str | None) -> bool:
    if value is None:
        return True
    try:
        date(2024, int(value[:2]), int(value[3:]))  # 2024 is a leap year: `02-29` is a date
    except ValueError:
        return False
    return True


def validate_kind_fields(draft: PlaceDraft) -> None:
    """Venues carry hours and exceptions, nature places carry access rules, never both."""
    if draft.kind == "venue":
        if draft.opening_hours is None:
            raise PlaceKindFieldsInvalidError("opening_hours")
        if draft.has_access:
            raise PlaceKindFieldsInvalidError("access")
    else:
        if not draft.has_access:
            raise PlaceKindFieldsInvalidError("access")
        if draft.opening_hours is not None:
            raise PlaceKindFieldsInvalidError("opening_hours")
        if draft.hours_exceptions:
            raise PlaceKindFieldsInvalidError("hours_exceptions")


def validate_hours(draft: PlaceDraft) -> None:
    if draft.opening_hours is not None:
        for key in WEEKDAY_KEYS:
            raw = draft.opening_hours.get(key) or ()
            if not _day_intervals_valid(parse_intervals(raw)):
                raise PlaceHoursInvalidError("opening_hours")
    seen: set[date] = set()
    for exception in draft.hours_exceptions:
        if exception.on_date in seen or not _exception_valid(exception):
            raise PlaceHoursInvalidError("hours_exceptions")
        seen.add(exception.on_date)
    start, end = draft.access_season_start, draft.access_season_end
    if (start is None) != (end is None) or not (
        _valid_season_bound(start) and _valid_season_bound(end)
    ):
        raise PlaceHoursInvalidError("access")


def _exception_valid(exception: HoursException) -> bool:
    if exception.is_closed:
        return not exception.intervals
    return bool(exception.intervals) and _day_intervals_valid(exception.intervals)


def validate_photos(draft: PlaceDraft) -> None:
    """At most ten photos, none twice, each with a Russian alt text."""
    media_ids = [photo.media_id for photo in draft.photos]
    if len(media_ids) > MAX_PHOTOS or len(set(media_ids)) != len(media_ids):
        raise PlacePhotoInvalidError()
    if any(not (photo.alt_text.get("ru") or "").strip() for photo in draft.photos):
        raise PlacePhotoAltTextRequiredError()
